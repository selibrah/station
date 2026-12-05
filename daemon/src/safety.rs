//! Unified Safety Policy, PII/Secret Redactor & Anti-Poisoning Page-Validity Classifier.
//!
//! Protects real logged-in accounts (Google, Upwork, Meta, Gmail, Codementor, banking)
//! and guarantees telemetry logs & self-improvement statistics are never poisoned by
//! transient Cloudflare Turnstile, CAPTCHA, HTTP 403/429, or login walls.

use crate::contract::{OpClass, PageValidity};

/// Sensitive domains where autonomous mutations are blocked by default.
const DEFAULT_SENSITIVE_PATTERNS: &[&str] = &[
    "cih.co.ma",
    "cihnet.co.ma",
    "attijariwafabank",
    "paypal.com/checkout",
    "paypal.com/myaccount/transfer",
    "stripe.com/payments",
    "upwork.com/nx/payments",
    "upwork.com/ab/payments",
    "accounts.google.com/signin/v2/challenge",
    "myaccount.google.com/security",
];

/// Returns true if `url` targets a sensitive financial/security surface.
pub fn is_sensitive_domain(url: &str) -> bool {
    let low = url.trim().to_ascii_lowercase();
    if DEFAULT_SENSITIVE_PATTERNS.iter().any(|p| low.contains(p)) {
        return true;
    }
    if let Ok(extra) = std::env::var("STATION_DENY_DOMAINS") {
        for item in extra.split(',').map(str::trim).filter(|s| !s.is_empty()) {
            if low.contains(&item.to_ascii_lowercase()) {
                return true;
            }
        }
    }
    false
}

/// Enforces lease read-only mode & sensitive-domain protection at the daemon boundary.
pub fn check_write_policy(
    lease_read_only: bool,
    op_class: OpClass,
    target_url: Option<&str>,
) -> Result<(), String> {
    if op_class == OpClass::ReadOnly {
        return Ok(());
    }
    if lease_read_only {
        return Err("POLICY_DENIED: lease is read_only=true; mutating operation rejected".to_string());
    }
    if let Some(url) = target_url {
        if is_sensitive_domain(url) {
            return Err(format!(
                "POLICY_DENIED: sensitive domain '{}' blocked for autonomous mutation",
                redact_sensitive(url)
            ));
        }
    }
    Ok(())
}

/// Classifies whether a loaded page is valid for DOM scraping/recipe tuning or
/// represents a challenge/login/error page that MUST be excluded from drift tuning.
pub fn classify_page_validity(
    url: &str,
    title: &str,
    body_excerpt: &str,
    http_status: Option<u16>,
) -> PageValidity {
    let u = url.to_ascii_lowercase();
    let t = title.to_ascii_lowercase();
    let b = body_excerpt.to_ascii_lowercase();

    // 1. Challenge / CAPTCHA / Turnstile detection (highest priority: never retry, never tune!)
    let challenge_markers = [
        "just a moment...",
        "attention required! | cloudflare",
        "verify you are human",
        "cf-turnstile",
        "challenges.cloudflare.com",
        "checking if the site connection is secure",
        "g-recaptcha",
        "hcaptcha",
        "access denied - sucuri",
        "pardon our interruption",
        "unusual traffic from your computer network",
    ];
    if challenge_markers
        .iter()
        .any(|m| t.contains(m) || b.contains(m) || u.contains(m))
    {
        return PageValidity::ChallengeCaptcha;
    }

    // 2. Login / Checkpoint wall detection
    let login_url_markers = [
        "accounts.google.com/v3/signin",
        "accounts.google.com/servicelogin",
        "facebook.com/checkpoint",
        "facebook.com/login",
        "upwork.com/ab/account-security/login",
        "linkedin.com/login",
        "linkedin.com/checkpoint",
        "/signin?",
        "/login?",
    ];
    if login_url_markers.iter().any(|m| u.contains(m))
        || (t.contains("sign in") && b.contains("password") && b.len() < 1500)
        || (t.contains("log in") && b.contains("password") && b.len() < 1500)
    {
        return PageValidity::LoginWall;
    }

    // 3. Browser / HTTP error pages
    if u.starts_with("chrome-error://")
        || matches!(http_status, Some(403) | Some(429) | Some(500..=599))
        || t.contains("403 forbidden")
        || t.contains("429 too many requests")
        || t.contains("502 bad gateway")
        || t.contains("503 service unavailable")
    {
        return PageValidity::HttpError;
    }

    // 4. Empty / unhydrated shell
    let trimmed = body_excerpt.trim();
    if trimmed.len() < 40 && !u.starts_with("about:") {
        return PageValidity::EmptyLoad;
    }

    PageValidity::Valid
}

/// Scrubs cookies, auth tokens, API keys, and sensitive headers before writing any log or DB row.
pub fn redact_sensitive(input: &str) -> String {
    let mut out = input.to_string();

    // Order matters: redact specific multi-token schemes & raw prefixes BEFORE generic header names!
    let secret_keys = [
        "__Secure-1PSIDTS",
        "__Secure-1PSIDCC",
        "__Secure-1PSID",
        "__Secure-3PSID",
        "SAPISID",
        "Bearer ",
        "bearer ",
        "Basic ",
        "basic ",
        "X-Station-Token",
        "x-station-token",
        "Authorization",
        "authorization",
        "eyJ",
        "AIza",
        "sk-",
    ];

    for key in secret_keys {
        out = redact_after_marker(&out, key);
    }

    out
}

fn redact_after_marker(text: &str, marker: &str) -> String {
    if !text.contains(marker) {
        return text.to_string();
    }
    let mut result = String::with_capacity(text.len());
    let mut rest = text;
    while let Some(idx) = rest.find(marker) {
        result.push_str(&rest[..idx]);
        let after_start = idx + marker.len();
        let after = &rest[after_start..];

        if marker == "AIza" || marker == "sk-" || marker == "eyJ" {
            result.push_str("[REDACTED_KEY]");
            let end = after
                .find(|c: char| !(c.is_ascii_alphanumeric() || c == '_' || c == '-' || c == '.'))
                .unwrap_or(after.len());
            rest = &after[end..];
            continue;
        }

        result.push_str(marker);
        // Optional separator (= or : with optional whitespace/quote)
        let mut sep_len = 0;
        for ch in after.chars() {
            if ch == '=' || ch == ':' || ch == ' ' || ch == '"' || ch == '\'' {
                sep_len += ch.len_utf8();
            } else {
                break;
            }
        }
        result.push_str(&after[..sep_len]);
        let val_slice = &after[sep_len..];
        let val_end = val_slice
            .find(|c: char| {
                c.is_whitespace() || matches!(c, ';' | '"' | '\'' | ',' | '}' | ']' | '&' | '\n' | '\r')
            })
            .unwrap_or(val_slice.len());
        if val_end > 0 {
            result.push_str("[REDACTED]");
        }
        rest = &val_slice[val_end..];
    }
    result.push_str(rest);
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn redacts_cookies_tokens_and_keys() {
        let raw = "Cookie: __Secure-1PSID=g.a000secret123; __Secure-1PSIDTS=sidts-xyz999; X-Station-Token: deadbeefcafebabe0123456789abcdef; Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig; key=AIzaSyTestKey123456";
        let clean = redact_sensitive(raw);
        assert!(!clean.contains("g.a000secret123"));
        assert!(!clean.contains("sidts-xyz999"));
        assert!(!clean.contains("deadbeefcafebabe"));
        assert!(!clean.contains("eyJhbGciOiJIUzI1NiJ9"));
        assert!(!clean.contains("AIzaSyTestKey123456"));
        assert!(clean.contains("[REDACTED]"));
        assert!(clean.contains("[REDACTED_KEY]"));
    }

    #[test]
    fn classifies_challenge_login_error_and_valid_pages() {
        assert_eq!(
            classify_page_validity("https://www.upwork.com/nx/find-work/", "Just a moment...", "Verify you are human cf-turnstile", Some(403)),
            PageValidity::ChallengeCaptcha
        );
        assert_eq!(
            classify_page_validity("https://www.upwork.com/ab/account-security/login", "Log In - Upwork", "Username and password required", Some(200)),
            PageValidity::LoginWall
        );
        assert_eq!(
            classify_page_validity("chrome-error://chromewebdata/", "This site can't be reached", "ERR_CONNECTION_REFUSED", None),
            PageValidity::HttpError
        );
        assert_eq!(
            classify_page_validity("https://www.upwork.com/nx/find-work/", "Upwork Jobs", "Loading...", Some(200)),
            PageValidity::EmptyLoad
        );
        assert_eq!(
            classify_page_validity("https://www.upwork.com/nx/find-work/", "Best Matches - Upwork", "Senior Rust Distributed Systems Engineer $120/hr posted 3 minutes ago — Build reliable CDP infrastructure.", Some(200)),
            PageValidity::Valid
        );
    }

    #[test]
    fn enforces_readonly_and_sensitive_domain_policy() {
        assert!(check_write_policy(true, OpClass::ReadOnly, Some("https://cih.co.ma")).is_ok());
        assert!(check_write_policy(true, OpClass::Mutating, Some("https://upwork.com")).is_err());
        assert!(check_write_policy(false, OpClass::Mutating, Some("https://www.upwork.com/nx/payments/withdraw")).is_err());
        assert!(check_write_policy(false, OpClass::Mutating, Some("https://www.upwork.com/nx/find-work")).is_ok());
    }
}
