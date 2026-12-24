plugins {
    id("com.android.application")
    id("com.chaquo.python")
}

android {
    namespace = "net.goodsleep.recorder"
    compileSdk = 35

    defaultConfig {
        applicationId = "net.goodsleep.recorder"
        minSdk = 26
        targetSdk = 35
        versionCode = 9
        versionName = "1.1.2"
        ndk {
            // OnePlus 8T / SD865 is arm64. x86_64 keeps the emulator honest.
            abiFilters += listOf("arm64-v8a")
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }

    // The analyzer writes JSON/HTML, no packaging step needed.
    packaging {
        resources.excludes += listOf("META-INF/*.kotlin_module")
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    sourceSets {
        getByName("main") {
            // The App UI (index.html / app.js / mobile.css / flows.*) is built
            // from analyze/sleepaudio/appui so NAS and phone share one copy.
            assets.srcDirs("../../analyze/sleepaudio/appui")
        }
    }
}

chaquopy {
    defaultConfig {
        // NAS runs 3.12.16 / numpy 2.2.6. Use 3.12 + 1.26.2 here: the wheel
        // exists and np.fft.rfft is bit-identical across these versions.
        version = "3.12"
        buildPython("C:/Users/hanhu/Code/good_sleep/.venv/Scripts/python.exe")
        pip {
            // Pre-fetched arm64 wheels: chaquo.com drops mid-download here.
            // --no-index + --find-links keeps pip off the network entirely.
            options("--no-index", "--find-links", "wheels")
            install("numpy==1.26.2")
        }
    }
    sourceSets {
        getByName("main") {
            // Same analyzer the NAS runs -- no second copy to drift.
            // Keep NAS tooling, fixtures, generated caches and desktop wheels
            // out of the phone image; only app_analyze.py and sleepaudio/**
            // are imported by the Android process.
            srcDir("../../analyze")
            exclude(
                ".dockerignore",
                "Dockerfile",
                "compose.yaml",
                "tools/**",
                "wheels/**",
                "sample-report/**",
                ".tmp_audio/**",
                "**/__pycache__/**",
                "**/*.pyc",
            )
        }
    }
}
