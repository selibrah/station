plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "dev.phonestation.v2"
    compileSdk = 35

    defaultConfig {
        applicationId = "dev.phonestation.v2"
        minSdk = 29
        targetSdk = 35
        versionCode = 13
        versionName = "0.5.7-pipe-shield"
    }

    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    // Zero-bloat Phase 0/1 core: Kotlin stdlib + Android SDK platform APIs only (no WebView, no heavy runtime)
    testImplementation("junit:junit:4.13.2")
}
