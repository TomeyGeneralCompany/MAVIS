plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

android {
    namespace = "com.tomeygeneral.mavis"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.tomeygeneral.mavis"
        minSdk = 26
        targetSdk = 35
        versionCode = 301
        versionName = "0.3.1"

        ndk {
            // arm64-v8a for Android phones/tablets; x86_64 for ChromeOS ARC++ Chromebooks
            abiFilters += listOf("arm64-v8a", "x86_64")
        }
    }

    signingConfigs {
        create("release") {
            val keystorePath = System.getenv("MAVIS_KEYSTORE_PATH")
            if (!keystorePath.isNullOrBlank() && file(keystorePath).exists()) {
                storeFile = file(keystorePath)
                storePassword = System.getenv("MAVIS_KEYSTORE_PASSWORD") ?: ""
                keyAlias = System.getenv("MAVIS_KEY_ALIAS") ?: "mavis"
                keyPassword = System.getenv("MAVIS_KEY_PASSWORD") ?: ""
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            val ks = System.getenv("MAVIS_KEYSTORE_PATH")
            signingConfig = if (!ks.isNullOrBlank() && file(ks).exists()) {
                signingConfigs.getByName("release")
            } else {
                signingConfigs.getByName("debug")
            }
        }
    }

    packaging {
        jniLibs {
            // Extract bundled native executables (libllama_server.so, optional libffmpeg.so / libqwen_tts.so)
            // into nativeLibraryDir so Android grants execute permission cleanly on Android 10+.
            useLegacyPackaging = true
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

chaquopy {
    defaultConfig {
        version = "3.11"
        pip {
            install("Pillow>=10.0.0")
            install("google-api-python-client>=2.100.0")
            install("google-auth-oauthlib>=1.1.0")
            install("google-auth>=2.0.0")
            install("tzdata>=2024.1")
        }
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.activity:activity-ktx:1.9.3")
    implementation("androidx.work:work-runtime-ktx:2.10.0")
    implementation("androidx.webkit:webkit:1.12.1")
    implementation("com.google.android.material:material:1.12.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
}
