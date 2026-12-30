// Top-level build file where you can add configuration options common to all sub-projects/modules.
plugins {
    alias(libs.plugins.android.application) apply false
    alias(libs.plugins.kotlin.compose) apply false
    alias(libs.plugins.ktlint) apply false
}

/*
 * Git hooks: download the pinned lefthook binary and install the hooks from
 * lefthook.yml, so every Gradle build/sync keeps them set up without a separate
 * tool install. The version is pinned in gradle/libs.versions.toml.
 */
abstract class InstallLefthookTask : DefaultTask() {
    @get:Input
    abstract val version: Property<String>

    @get:Internal
    abstract val repoRoot: DirectoryProperty

    @get:Internal
    abstract val toolsDir: DirectoryProperty

    @get:Inject
    abstract val execOps: ExecOperations

    @TaskAction
    fun install() {
        val root = repoRoot.get().asFile
        if (!root.resolve(".git").exists()) {
            logger.info("Not a git checkout; skipping lefthook install.")
            return
        }

        val os = System.getProperty("os.name").lowercase()
        val arch = System.getProperty("os.arch").lowercase()
        val osName =
            when {
                os.contains("win") -> "Windows"
                os.contains("mac") -> "MacOS"
                else -> "Linux"
            }
        val archName = if (arch == "aarch64" || arch == "arm64") "arm64" else "x86_64"
        val ext = if (osName == "Windows") ".exe" else ""
        val v = version.get()

        val binary = toolsDir.get().asFile.resolve("$v/lefthook$ext")
        if (!binary.exists()) {
            val url = "https://github.com/evilmartians/lefthook/releases/download/v$v/lefthook_${v}_${osName}_$archName$ext"
            logger.lifecycle("Downloading lefthook $v from $url")
            binary.parentFile.mkdirs()
            val tmp = File(binary.path + ".part")
            java.net.URI(url).toURL().openStream().use { input ->
                tmp.outputStream().use { input.copyTo(it) }
            }
            tmp.setExecutable(true)
            tmp.renameTo(binary)
        }

        // Point the generated hook scripts at this binary (lefthook-local.yml is
        // git-ignored). Leave a hand-written local config alone.
        val localConfig = root.resolve("lefthook-local.yml")
        val marker = "# Managed by Gradle installLefthook"
        if (!localConfig.exists() || localConfig.readText().startsWith(marker)) {
            localConfig.writeText("$marker\nlefthook: \"${binary.invariantSeparatorsPath}\"\n")
        }

        execOps.exec {
            workingDir = root
            commandLine(binary.absolutePath, "install")
        }
    }
}

val installLefthook = tasks.register<InstallLefthookTask>("installLefthook") {
    group = "git hooks"
    description = "Downloads the pinned lefthook and installs the git hooks."
    version.set(libs.versions.lefthook)
    repoRoot.set(layout.projectDirectory)
    toolsDir.set(layout.projectDirectory.dir(".gradle/lefthook"))
    // Skip in CI, and re-run when the version or hook config changes.
    onlyIf { System.getenv("CI") == null }
    inputs.file(layout.projectDirectory.file("lefthook.yml"))
    outputs.file(layout.projectDirectory.file(".git/hooks/pre-commit"))
}

subprojects {
    tasks.matching { it.name == "preBuild" }.configureEach { dependsOn(installLefthook) }
}
