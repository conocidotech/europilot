plugins {
  id("com.android.application")
  id("org.jetbrains.kotlin.android")
}

android {
  namespace = "eu.europilot.car"
  compileSdk = 35
  defaultConfig {
    applicationId = "eu.europilot.car"
    minSdk = 26
    targetSdk = 35
    versionCode = 1
    versionName = "0.1.0"
  }
  // Fixed signing key (EUROPILOT-79): Keeper "europilot-carapp-keystore-b64" / "-password",
  // in CI as CARAPP_KEYSTORE_* secrets. Without it every CI run signed with a fresh debug key
  // and Android refused the next version as an update. No env -> Android's local debug key
  // (only for a developer's own machine; CI refuses that, see carapp.yaml).
  val ks = System.getenv("CARAPP_KEYSTORE_FILE")
  if (ks != null) {
    signingConfigs {
      create("europilot") {
        storeFile = file(ks)
        storePassword = System.getenv("CARAPP_KEYSTORE_PASSWORD")
        keyAlias = "europilot-car"
        keyPassword = System.getenv("CARAPP_KEYSTORE_PASSWORD")
        storeType = "PKCS12"
      }
    }
    buildTypes {
      getByName("debug") { signingConfig = signingConfigs.getByName("europilot") }
      getByName("release") { signingConfig = signingConfigs.getByName("europilot") }
    }
  }
  buildFeatures { buildConfig = true }
  compileOptions {
    sourceCompatibility = JavaVersion.VERSION_17
    targetCompatibility = JavaVersion.VERSION_17
  }
  kotlinOptions { jvmTarget = "17" }
}

dependencies {
  implementation("androidx.car.app:app:1.7.0")
  implementation("androidx.car.app:app-projected:1.7.0")   // Android Auto
  implementation("androidx.appcompat:appcompat:1.7.0")
  testImplementation("junit:junit:4.13.2")
  testImplementation("org.json:json:20240303")   // Android's org.json is a stub in JVM unit tests
}
