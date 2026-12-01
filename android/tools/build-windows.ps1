param(
    [string]$JdkPath = $env:JAVA_HOME,
    [string]$SdkPath = $env:ANDROID_HOME,
    [string[]]$Tasks = @(':app:assembleDebug', ':app:testDebugUnitTest', ':app:lintDebug')
)

# Build-only workaround for Windows installations where Java's AF_UNIX selector
# pipe fails, while TCP loopback works. The installed JDK and APK are not patched.
$ErrorActionPreference = 'Stop'
$workspace = Split-Path $PSScriptRoot -Parent
$support = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Codex/Soporte/Herramientas/Android'
if (!(Test-Path -LiteralPath $support)) { $support = Join-Path ([Environment]::GetFolderPath('UserProfile')) 'Documents/Codex/Soporte/Herramientas/Android' }
if (!$JdkPath -and (Test-Path -LiteralPath "$support/jdk/bin/javac.exe")) { $JdkPath = Join-Path $support 'jdk' }
if (!$SdkPath -and (Test-Path -LiteralPath "$support/sdk/platforms")) { $SdkPath = Join-Path $support 'sdk' }
if (!$SdkPath -and $env:ANDROID_SDK_ROOT) { $SdkPath = $env:ANDROID_SDK_ROOT }
if (!$SdkPath -or !(Test-Path -LiteralPath "$SdkPath/platforms")) { throw 'Indica -SdkPath con el Android SDK (sin Android Studio).'; }
if (!$JdkPath) {
    $javac = Get-Command javac.exe -ErrorAction SilentlyContinue
    if ($javac) { $JdkPath = Split-Path (Split-Path $javac.Source -Parent) -Parent }
}
if (!$JdkPath -or !(Test-Path -LiteralPath "$JdkPath/bin/javac.exe")) {
    throw 'Indica -JdkPath con un JDK completo (17 recomendado).'
}
$JdkPath = (Resolve-Path -LiteralPath $JdkPath).Path
$work = Join-Path $workspace '.codex-tools/gradle-loopback'
New-Item -ItemType Directory -Force $work | Out-Null
$probe = @'
import java.net.*;
import java.nio.channels.*;
public class LoopbackProbe {
  public static void main(String[] args) throws Exception {
    try (ServerSocketChannel server = ServerSocketChannel.open()) {
      server.bind(new InetSocketAddress("127.0.0.1", 0));
      try (SocketChannel client = SocketChannel.open(server.getLocalAddress());
           SocketChannel accepted = server.accept()) {
        System.out.println("TCP loopback OK");
      }
    }
    try (Selector selector = Selector.open()) {
      System.out.println("Selector OK");
    }
  }
}
'@
[IO.File]::WriteAllText((Join-Path $work 'LoopbackProbe.java'), $probe)
& "$JdkPath/bin/javac.exe" -d $work "$work/LoopbackProbe.java"
if ($LASTEXITCODE -ne 0) { throw 'No se pudo compilar el diagnóstico Java.' }
$oldJavaHome = $env:JAVA_HOME
$oldAndroidHome = $env:ANDROID_HOME
$oldOptions = $env:JAVA_TOOL_OPTIONS
Push-Location $workspace
try {
    $env:JAVA_HOME = $JdkPath
    $env:ANDROID_HOME = (Resolve-Path -LiteralPath $SdkPath).Path
    $probeLog = Join-Path $work 'probe.log'
    & "$JdkPath/bin/java.exe" -cp $work LoopbackProbe *> $probeLog
    if ($LASTEXITCODE -ne 0) {
        $failure = [IO.File]::ReadAllText($probeLog)
        if (!$failure.Contains('TCP loopback OK') -or
            !$failure.Contains('sun.nio.ch.UnixDomainSockets.connect') -or
            !$failure.Contains('Unable to establish loopback connection')) {
            throw "Fallo Java distinto del caso conocido. Revisa $probeLog"
        }
        Write-Host 'Canal Unix de Java defectuoso; preparando canal TCP solo para esta compilación.'
        $src = Join-Path $work 'src/sun/nio/ch'
        New-Item -ItemType Directory -Force $src | Out-Null
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $archive = [IO.Compression.ZipFile]::OpenRead("$JdkPath/lib/src.zip")
        try {
            $entry = $archive.GetEntry('java.base/sun/nio/ch/PipeImpl.java')
            if (!$entry) { throw 'El JDK no contiene el código de PipeImpl.' }
            $reader = [IO.StreamReader]::new($entry.Open())
            try { $source = $reader.ReadToEnd() } finally { $reader.Dispose() }
        } finally { $archive.Dispose() }
        $expected = 'ssc = createListener(preferUnixDomain);'
        if (!$source.Contains($expected)) { throw 'Versión Java no compatible con esta corrección.' }
        $source = $source.Replace($expected, 'ssc = createListener(false);')
        [IO.File]::WriteAllText((Join-Path $src 'PipeImpl.java'), $source)
        $patch = Join-Path $work 'patch'
        & "$JdkPath/bin/javac.exe" --patch-module "java.base=$work/src" -d $patch "$src/PipeImpl.java" *> "$work/compile.log"
        if ($LASTEXITCODE -ne 0) { throw "No se pudo preparar la corrección. Revisa $work/compile.log" }
        # JAVA_TOOL_OPTIONS also reaches Gradle workers and its single-use daemon.
        $env:JAVA_TOOL_OPTIONS = ($oldOptions + ' --patch-module=java.base="' + $patch + '"').Trim()
        & "$JdkPath/bin/java.exe" -cp $work LoopbackProbe *> "$work/patched-probe.log"
        if ($LASTEXITCODE -ne 0) { throw 'La corrección no supera el diagnóstico; no se inicia Gradle.' }
    }
    & (Join-Path $workspace 'gradlew.bat') --no-daemon @Tasks
    if ($LASTEXITCODE -ne 0) { throw "Gradle terminó con código $LASTEXITCODE." }
} finally {
    $env:JAVA_HOME = $oldJavaHome
    $env:ANDROID_HOME = $oldAndroidHome
    $env:JAVA_TOOL_OPTIONS = $oldOptions
    Pop-Location
}
