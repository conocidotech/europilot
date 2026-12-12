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
