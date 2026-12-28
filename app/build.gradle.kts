plugins { id("com.android.application") version "8.7.3" }

android {
    namespace = "com.vinylnowplaying.tv"
    compileSdk = 34
    defaultConfig {
        applicationId = "com.vinylnowplaying.tv"
        minSdk = 26
        targetSdk = 34
        versionCode = (System.getenv("GITHUB_RUN_NUMBER") ?: "1").toInt()
        versionName = "0.2"
    }
    signingConfigs {
        // Android's standard test key and password. It is kept in the repo so
        // that every build can update the app already on the TV.
        getByName("debug") { storeFile = file("debug.keystore") }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}
