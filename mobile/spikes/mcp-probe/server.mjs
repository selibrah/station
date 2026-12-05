#!/usr/bin/env node
/**
 * Spike 0A — Falsification-First Streamable HTTP MCP + OAuth 2.1 Wire Probe
 *
 * Zero-dependency Node 22 server implementing:
 *   - RFC 9728 Protected Resource Metadata: /.well-known/oauth-protected-resource
 *   - RFC 8414 Authorization Server Metadata: /.well-known/oauth-authorization-server
 *   - RFC 7591 Dynamic Client Registration: POST /oauth/register
 *   - OAuth 2.1 Authorization Code + PKCE (S256): GET /oauth/authorize, POST /oauth/token
 *   - MCP Streamable HTTP (2025-03-26 / 2025-06-18): POST /mcp, GET /mcp, DELETE /mcp
 *   - Raw HTTP wire logger -> ./wire.log (captures Google/Gemini headers, redirect_uris, timeouts)
 */

import http from "node:http";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PORT = Number(process.env.PORT || 19828);
const REQUIRE_AUTH = process.env.REQUIRE_AUTH !== "0"; // default true (Gemini OAuth probe)
const WIRE_LOG = path.join(__dirname, "wire.log");

// In-memory OAuth & MCP session stores (ephemeral spike probe)
const clients = new Map();
const authCodes = new Map();
const tokens = new Map();
const sessions = new Map();

// Pre-register a static fallback client in case caller doesn't use DCR
clients.set("phone-station-probe", {
  client_id: "phone-station-probe",
  client_secret: "probe-secret-change-me",
  redirect_uris: [],
});

function logWire(entry) {
  const line = JSON.stringify({ ts: new Date().toISOString(), ...entry });
  fs.appendFileSync(WIRE_LOG, line + "\n");
}

function getPublicOrigin(req) {
  if (process.env.PUBLIC_URL) return process.env.PUBLIC_URL.replace(/\/+$/, "");
  const proto = (req.headers["x-forwarded-proto"] || "http").toString().split(",")[0].trim();
  const host = (req.headers["x-forwarded-host"] || req.headers.host || `127.0.0.1:${PORT}`)
    .toString()
    .split(",")[0]
    .trim();
  return `${proto}://${host}`;
}

function sha256Base64Url(input) {
  return crypto
    .createHash("sha256")
    .update(input)
    .digest("base64")
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/g, "");
}

function readBody(req) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    req.on("data", (chunk) => {
      size += chunk.length;
      if (size > 2 * 1024 * 1024) {
        reject(new Error("Body too large"));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on("end", () => resolve(Buffer.concat(chunks).toString("utf8")));
    req.on("error", reject);
  });
}

function sendJson(res, status, obj, extraHeaders = {}) {
  const body = JSON.stringify(obj);
  res.writeHead(status, {
    "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": "no-store",
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "Authorization, Content-Type, Accept, Mcp-Session-Id, MCP-Protocol-Version",
    "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
    "Access-Control-Expose-Headers": "Mcp-Session-Id, WWW-Authenticate",
    ...extraHeaders,
  });
  res.end(body);
}

const TOOLS = [
  {
    name: "phone_ping",
    description:
      "Phase 0 Spike 0A diagnostic ping. Returns server timestamp, caller session ID, and echoes optional note to prove Gemini Remote MCP connectivity.",
    inputSchema: {
      type: "object",
      properties: {
        note: { type: "string", description: "Optional diagnostic echo note" },
      },
    },
  },
  {
    name: "phone_latency_test",
    description:
      "Phase 0 Spike 0A timeout probe. Waits `delay_ms` (0..35000) before responding to measure the MCP client's actual HTTP tool-call timeout ceiling.",
    inputSchema: {
      type: "object",
      properties: {
        delay_ms: {
          type: "integer",
          description: "Milliseconds to wait before returning (default: 5000, max: 35000)",
        },
      },
    },
  },
];

async function handleMcpRpc(msg, sessionId) {
  const { id, method, params = {} } = msg;
  if (id === undefined || id === null) {
    // JSON-RPC notification (e.g. notifications/initialized) -> HTTP 202 Accepted
    return null;
  }

  if (method === "initialize") {
    const clientVer = typeof params.protocolVersion === "string" ? params.protocolVersion : "2025-03-26";
    const negotiated = clientVer.startsWith("2025-") || clientVer.startsWith("2024-") ? clientVer : "2025-03-26";
    return {
      jsonrpc: "2.0",
      id,
      result: {
        protocolVersion: negotiated,
        capabilities: { tools: { listChanged: false } },
        serverInfo: { name: "phone-station-spike0a", version: "0.1.0-spike" },
        instructions:
          "Phase 0 Spike 0A probe server for Phone Station v2. Call phone_ping to verify connectivity or phone_latency_test to measure timeout ceiling.",
      },
    };
  }

  if (method === "ping") {
    return { jsonrpc: "2.0", id, result: {} };
  }

  if (method === "tools/list") {
    return { jsonrpc: "2.0", id, result: { tools: TOOLS } };
  }

  if (method === "tools/call") {
    const name = params.name;
    const args = params.arguments || {};
    if (name === "phone_ping") {
      const payload = {
        ok: true,
        spike: "0A",
        device_target: "SM-G781B (RFCR708JM5A)",
        session_id: sessionId,
        note: args.note || null,
        server_time: new Date().toISOString(),
      };
      return {
        jsonrpc: "2.0",
        id,
        result: {
          content: [{ type: "text", text: JSON.stringify(payload, null, 2) }],
          isError: false,
        },
      };
    }

    if (name === "phone_latency_test") {
      const delay = Math.max(0, Math.min(35000, Number(args.delay_ms ?? 5000)));
      const t0 = Date.now();
      await new Promise((r) => setTimeout(r, delay));
      const payload = {
        ok: true,
        requested_delay_ms: delay,
        actual_ms: Date.now() - t0,
        server_time: new Date().toISOString(),
      };
      return {
        jsonrpc: "2.0",
        id,
        result: {
          content: [{ type: "text", text: JSON.stringify(payload, null, 2) }],
          isError: false,
        },
      };
    }

    return {
      jsonrpc: "2.0",
      id,
      result: {
        content: [{ type: "text", text: `Unknown tool: ${name}` }],
        isError: true,
      },
    };
  }

  return {
    jsonrpc: "2.0",
    id,
    error: { code: -32601, message: `Method not found: ${method}` },
  };
}

const server = http.createServer(async (req, res) => {
  const urlObj = new URL(req.url || "/", `http://${req.headers.host || "127.0.0.1"}`);
  const pathname = urlObj.pathname;
  const origin = getPublicOrigin(req);

  if (req.method === "OPTIONS") {
    res.writeHead(204, {
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Headers": "Authorization, Content-Type, Accept, Mcp-Session-Id, MCP-Protocol-Version",
      "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
      "Access-Control-Expose-Headers": "Mcp-Session-Id, WWW-Authenticate",
    });
    res.end();
    return;
  }

  let rawBody = "";
  if (req.method === "POST" || req.method === "PUT") {
    try {
      rawBody = await readBody(req);
    } catch (e) {
      sendJson(res, 413, { error: String(e) });
      return;
    }
  }

  logWire({
    dir: "IN",
    method: req.method,
    path: pathname + urlObj.search,
    origin,
    headers: {
      "user-agent": req.headers["user-agent"],
      accept: req.headers["accept"],
      "content-type": req.headers["content-type"],
      "mcp-session-id": req.headers["mcp-session-id"],
      "mcp-protocol-version": req.headers["mcp-protocol-version"],
      authorization: req.headers["authorization"] ? "<present>" : undefined,
      "x-forwarded-for": req.headers["x-forwarded-for"],
    },
    body_preview: rawBody.slice(0, 1200),
  });

  // Health endpoint
  if (req.method === "GET" && pathname === "/health") {
    sendJson(res, 200, {
      ok: true,
      spike: "0A",
      require_auth: REQUIRE_AUTH,
      public_origin: origin,
      mcp_url: `${origin}/mcp`,
      registered_clients: clients.size,
      active_tokens: tokens.size,
      active_sessions: sessions.size,
    });
    return;
  }

  // RFC 9728 — Protected Resource Metadata (both root and /mcp scoped)
  if (
    req.method === "GET" &&
    (pathname === "/.well-known/oauth-protected-resource" ||
      pathname === "/.well-known/oauth-protected-resource/mcp")
  ) {
    sendJson(res, 200, {
      resource: `${origin}/mcp`,
      authorization_servers: [origin],
      bearer_methods_supported: ["header"],
      scopes_supported: ["phone:probe"],
    });
    return;
  }

  // RFC 8414 — Authorization Server Metadata (also openid-configuration alias)
  if (
    req.method === "GET" &&
    (pathname === "/.well-known/oauth-authorization-server" ||
      pathname === "/.well-known/openid-configuration")
  ) {
    sendJson(res, 200, {
      issuer: origin,
      authorization_endpoint: `${origin}/oauth/authorize`,
      token_endpoint: `${origin}/oauth/token`,
      registration_endpoint: `${origin}/oauth/register`,
      response_types_supported: ["code"],
      grant_types_supported: ["authorization_code", "refresh_token"],
      token_endpoint_auth_methods_supported: ["none", "client_secret_post", "client_secret_basic"],
      code_challenge_methods_supported: ["S256"],
      scopes_supported: ["phone:probe"],
      authorization_response_iss_parameter_supported: true,
    });
    return;
  }

  // RFC 7591 — Dynamic Client Registration
  if (req.method === "POST" && pathname === "/oauth/register") {
    let payload = {};
    try {
      payload = JSON.parse(rawBody || "{}");
    } catch {
      sendJson(res, 400, { error: "invalid_client_metadata" });
      return;
    }
    const client_id = `dyn-${crypto.randomBytes(10).toString("hex")}`;
    const authMethod = payload.token_endpoint_auth_method || "none";
    const client_secret = authMethod === "none" ? undefined : crypto.randomBytes(24).toString("hex");
    const record = {
      client_id,
      ...(client_secret ? { client_secret } : {}),
      client_name: payload.client_name || "MCP Client",
      redirect_uris: Array.isArray(payload.redirect_uris) ? payload.redirect_uris : [],
      grant_types: payload.grant_types || ["authorization_code"],
      response_types: payload.response_types || ["code"],
      token_endpoint_auth_method: authMethod,
      client_id_issued_at: Math.floor(Date.now() / 1000),
    };
    clients.set(client_id, record);
    logWire({ dir: "EVENT", event: "oauth_dcr", client_id, redirect_uris: record.redirect_uris, client_name: record.client_name });
    sendJson(res, 201, record);
    return;
  }

  // OAuth 2.1 Authorization Endpoint (renders 1-click approval page to log exact redirect_uri & PKCE params)
  if (req.method === "GET" && pathname === "/oauth/authorize") {
    const client_id = urlObj.searchParams.get("client_id") || "";
    const redirect_uri = urlObj.searchParams.get("redirect_uri") || "";
    const state = urlObj.searchParams.get("state") || "";
    const code_challenge = urlObj.searchParams.get("code_challenge") || "";
    const code_challenge_method = urlObj.searchParams.get("code_challenge_method") || "S256";
    const scope = urlObj.searchParams.get("scope") || "phone:probe";
    const resource = urlObj.searchParams.get("resource") || `${origin}/mcp`;

    if (!redirect_uri || !/^https?:\/\//i.test(redirect_uri)) {
      sendJson(res, 400, { error: "invalid_request", error_description: "Valid redirect_uri required" });
      return;
    }

    const code = crypto.randomBytes(24).toString("hex");
    authCodes.set(code, {
      client_id,
      redirect_uri,
      code_challenge,
      code_challenge_method,
      scope,
      resource,
      expires_at: Date.now() + 5 * 60 * 1000,
    });

    const target = new URL(redirect_uri);
    target.searchParams.set("code", code);
    if (state) target.searchParams.set("state", state);
    target.searchParams.set("iss", origin); // RFC 9207

    logWire({
      dir: "EVENT",
      event: "oauth_authorize",
      client_id,
      redirect_uri,
      has_pkce: Boolean(code_challenge),
      code_challenge_method,
      scope,
    });

    const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    res.writeHead(200, { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" });
    res.end(`<!doctype html>
<html><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>Phone Station Spike 0A — Approve OAuth</title>
<style>body{font-family:-apple-system,system-ui,sans-serif;max-width:520px;margin:40px auto;padding:20px;background:#0b1020;color:#e5edf7}
.card{background:#121a30;border:1px solid #263456;border-radius:14px;padding:24px}
code{background:#090d1a;padding:2px 6px;border-radius:6px;word-break:break-all;font-size:12px}
a.btn{display:inline-block;margin-top:18px;padding:12px 20px;background:#10b981;color:#052e16;font-weight:700;border-radius:10px;text-decoration:none}</style></head>
<body><div class="card">
<h2>Phone Station v2 — Spike 0A OAuth Probe</h2>
<p>Client: <code>${esc(client_id || "(unregistered)")}</code></p>
<p>Redirect URI: <code>${esc(redirect_uri)}</code></p>
<p>PKCE: <code>${esc(code_challenge_method)}</code> (${code_challenge ? "present" : "missing"})</p>
<a class="btn" href="${esc(target.toString())}">Approve Probe Access</a>
</div></body></html>`);
    return;
  }

  // OAuth 2.1 Token Endpoint
  if (req.method === "POST" && pathname === "/oauth/token") {
    let params;
    if ((req.headers["content-type"] || "").includes("application/json")) {
      try {
        params = new URLSearchParams(JSON.parse(rawBody || "{}"));
      } catch {
        sendJson(res, 400, { error: "invalid_request" });
        return;
      }
    } else {
      params = new URLSearchParams(rawBody);
    }

    const grant_type = params.get("grant_type");
    if (grant_type !== "authorization_code") {
      sendJson(res, 400, { error: "unsupported_grant_type" });
      return;
    }

    const code = params.get("code") || "";
    const code_verifier = params.get("code_verifier") || "";
    const redirect_uri = params.get("redirect_uri") || "";
    const rec = authCodes.get(code);
    if (!rec || rec.expires_at < Date.now()) {
      sendJson(res, 400, { error: "invalid_grant", error_description: "Code invalid or expired" });
      return;
    }
    authCodes.delete(code);

    if (redirect_uri && rec.redirect_uri !== redirect_uri) {
      sendJson(res, 400, { error: "invalid_grant", error_description: "redirect_uri mismatch" });
      return;
    }
    if (rec.code_challenge) {
      if (!code_verifier || sha256Base64Url(code_verifier) !== rec.code_challenge) {
        sendJson(res, 400, { error: "invalid_grant", error_description: "PKCE S256 verification failed" });
        return;
      }
    }

    const access_token = `pst0a_${crypto.randomBytes(24).toString("hex")}`;
    tokens.set(access_token, {
      client_id: rec.client_id,
      scope: rec.scope,
      expires_at: Date.now() + 3600 * 1000,
    });
    logWire({ dir: "EVENT", event: "oauth_token_issued", client_id: rec.client_id, scope: rec.scope });
    sendJson(res, 200, {
      access_token,
      token_type: "Bearer",
      expires_in: 3600,
      scope: rec.scope,
    });
    return;
  }

  // MCP Streamable HTTP Endpoint (/mcp)
  if (pathname === "/mcp") {
    if (REQUIRE_AUTH) {
      const auth = (req.headers["authorization"] || "").toString();
      const bearer = auth.startsWith("Bearer ") ? auth.slice(7).trim() : "";
      const tok = bearer ? tokens.get(bearer) : null;
      if (!tok || tok.expires_at < Date.now()) {
        const wwwAuth = `Bearer resource_metadata="${origin}/.well-known/oauth-protected-resource", scope="phone:probe"`;
        logWire({ dir: "OUT", status: 401, path: "/mcp", www_authenticate: wwwAuth });
        sendJson(res, 401, { error: "unauthorized" }, { "WWW-Authenticate": wwwAuth });
        return;
      }
    }

    if (req.method === "DELETE") {
      const sid = req.headers["mcp-session-id"]?.toString();
      if (sid) sessions.delete(sid);
      res.writeHead(204);
      res.end();
      return;
    }

    if (req.method === "GET") {
      // Optional SSE notification stream (keep clean 405 if client only uses POST, or open heartbeat SSE)
      if ((req.headers["accept"] || "").includes("text/event-stream")) {
        res.writeHead(200, {
          "Content-Type": "text/event-stream",
          "Cache-Control": "no-cache",
          Connection: "keep-alive",
          "Access-Control-Allow-Origin": "*",
        });
        res.write(": connected\n\n");
        const iv = setInterval(() => res.write(": keepalive\n\n"), 15000);
        req.on("close", () => clearInterval(iv));
        return;
      }
      sendJson(res, 405, { error: "Method Not Allowed — POST JSON-RPC to /mcp" });
      return;
    }

    if (req.method === "POST") {
      let msg;
      try {
        msg = JSON.parse(rawBody || "{}");
      } catch {
        sendJson(res, 400, { jsonrpc: "2.0", id: null, error: { code: -32700, message: "Parse error" } });
        return;
      }

      let sid = req.headers["mcp-session-id"]?.toString();
      if (!sid) {
        sid = `sess-${crypto.randomBytes(12).toString("hex")}`;
        sessions.set(sid, { created_at: Date.now() });
      }

      const messages = Array.isArray(msg) ? msg : [msg];
      const replies = [];
      for (const m of messages) {
        const r = await handleMcpRpc(m, sid);
        if (r) replies.push(r);
      }

      if (replies.length === 0) {
        res.writeHead(202, {
          "Mcp-Session-Id": sid,
          "Access-Control-Allow-Origin": "*",
          "Access-Control-Expose-Headers": "Mcp-Session-Id",
        });
        res.end();
        return;
      }

      const out = Array.isArray(msg) ? replies : replies[0];
      logWire({ dir: "OUT", status: 200, path: "/mcp", method: msg.method || "batch", session_id: sid });
      sendJson(res, 200, out, { "Mcp-Session-Id": sid });
      return;
    }
  }

  sendJson(res, 404, { error: "not_found", path: pathname });
});

server.listen(PORT, "127.0.0.1", () => {
  console.log(`Spike 0A MCP Wire Probe listening on http://127.0.0.1:${PORT}/mcp (auth=${REQUIRE_AUTH})`);
  console.log(`Wire log: ${WIRE_LOG}`);
});
