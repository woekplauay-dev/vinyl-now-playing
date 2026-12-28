plugins { id("com.android.application") version "8.7.3" }

// The relay's public address, on one line, such as https://example.onrender.com
val relay = rootProject.file("relay-url.txt").readText().trim().trimEnd('/')
require(Regex("https://[a-z0-9.-]+").matches(relay)) { "relay-url.txt must hold one https address" }

android {
    namespace = "com.vinylnowplaying.tv"
    compileSdk = 34
    defaultConfig {
        applicationId = "com.vinylnowplaying.tv"
        minSdk = 26
        targetSdk = 34
        versionCode = (System.getenv("GITHUB_RUN_NUMBER") ?: "1").toInt()
        versionName = "0.3"
        buildConfigField("String", "RELAY", "\"$relay\"")
    }
    buildFeatures { buildConfig = true }
    // Share the font with the web pages.
    sourceSets["main"].assets.srcDir(layout.buildDirectory.dir("font"))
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

val copyFont by tasks.registering(Copy::class) {
    from("../web") { include("inter-tight*") }
    into(layout.buildDirectory.dir("font"))
}
tasks.named("preBuild") { dependsOn(copyFont) }
