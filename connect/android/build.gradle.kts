plugins {
    id("com.android.library")
    id("org.jetbrains.kotlin.android")
}

// A pinned model download is a build input. The Android library has no network permission.
val offlineAssets = layout.buildDirectory.dir("generated/wordbricks/assets")
val prepareWordBricks by tasks.registering(Exec::class) {
    inputs.files("assets.py", "models.json")
    outputs.dir(offlineAssets)
    val python = providers.gradleProperty("wordbricks.python").orNull ?: if (System.getProperty("os.name").startsWith("Windows")) {
        val sdk = providers.environmentVariable("LOCALAPPDATA").orNull
            ?.let { File(it, "WordBricks/SDK/runtime/python.exe") }
        sdk?.takeIf { it.isFile }?.absolutePath ?: "python"
    } else "python3"
    commandLine(python, "-I", "-B", "assets.py", offlineAssets.get().asFile)
    if (gradle.startParameter.isOffline) args("--offline")
}

android {
    namespace = "uz.vetka.wordbricks.connect"
    compileSdk = 36
    defaultConfig { minSdk = 26 }
    sourceSets.getByName("main").assets.srcDir(offlineAssets)
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

tasks.named("preBuild").configure { dependsOn(prepareWordBricks) }

kotlin {
    jvmToolchain(21)
    compilerOptions {
        jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17)
    }
}

dependencies {
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.11.0")
    testImplementation("junit:junit:4.13.2")
}
