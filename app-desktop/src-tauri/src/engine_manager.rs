//! Ciclo de vida del motor Python desde el host Rust.
//!
//! - Resolución sin rutas fijas: `LAINA_ENGINE_BIN` (override explícito) →
//!   `<resource_dir>/engine/laina-engine.exe` (producción empaquetada) →
//!   `LAINA_ENGINE_DIR` o descubrimiento relativo de `engine/pyproject.toml` →
//!   `engine/.venv/Scripts/python.exe -m engine.api.server` →
//!   `uv run --directory <engine_dir> python -m engine.api.server`.
//! - Arranque con `CREATE_NO_WINDOW`, `LAINA_ENGINE_PORT=0` (salvo override),
//!   `LAINA_SESSION_TOKEN` criptográfico (nunca logueado), propagación de
//!   `LAINA_RESOURCES_DIR` / `LAINA_NODE_BIN` en modo empaquetado (sin pisar
//!   overrides del entorno padre) y asignación inmediata al `WindowsJobObject`.
//! - Handshake por stdout `{"event":"engine.listening",...}` + sondeo `GET /health`.
//! - Apagado ordenado `POST /shutdown` + espera hasta 6 s + `kill()` de respaldo.

use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::mpsc::{self, Receiver, RecvTimeoutError};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};

use crate::config_store;
use crate::job_object::WindowsJobObject;

pub const ENV_ENGINE_BIN: &str = "LAINA_ENGINE_BIN";
pub const ENV_ENGINE_DIR: &str = "LAINA_ENGINE_DIR";
pub const ENV_SESSION_TOKEN: &str = "LAINA_SESSION_TOKEN";
pub const ENV_ENGINE_PORT: &str = "LAINA_ENGINE_PORT";
pub const ENV_RESOURCES_DIR: &str = "LAINA_RESOURCES_DIR";
pub const ENV_NODE_BIN: &str = "LAINA_NODE_BIN";

pub const LOOPBACK_HOST: &str = "127.0.0.1";
pub const DEFAULT_STARTUP_TIMEOUT: Duration = Duration::from_secs(20);
pub const DEFAULT_SHUTDOWN_TIMEOUT: Duration = Duration::from_secs(6);

pub const STATUS_STOPPED: &str = "stopped";
pub const STATUS_STARTING: &str = "starting";
pub const STATUS_READY: &str = "ready";
pub const STATUS_ERROR: &str = "error";

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

/// Datos de conexión que consume el frontend vía IPC (nombres snake_case).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct EngineConnection {
    pub base_url: String,
    pub ws_url: String,
    pub token: String,
    pub port: u16,
    pub status: String,
    pub last_error: Option<String>,
}

impl EngineConnection {
    fn stopped() -> Self {
        Self {
            base_url: String::new(),
            ws_url: String::new(),
            token: String::new(),
            port: 0,
            status: STATUS_STOPPED.to_string(),
            last_error: None,
        }
    }

    fn starting() -> Self {
        Self {
            status: STATUS_STARTING.to_string(),
            ..Self::stopped()
        }
    }
}

/// Resolución del comando a lanzar para el motor.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EngineLaunch {
    pub program: PathBuf,
    pub args: Vec<String>,
    pub cwd: Option<PathBuf>,
}

fn non_empty_env<F>(env: &F, key: &str) -> Option<String>
where
    F: Fn(&str) -> Option<String>,
{
    env(key).and_then(|value| {
        let trimmed = value.trim();
        if trimmed.is_empty() {
            None
        } else {
            Some(trimmed.to_string())
        }
    })
}

/// Elimina el prefijo extendido de Windows (`\\?\`) que puede devolver
/// `resource_dir()`/`canonicalize()`. Convierte `\\?\UNC\server\share` en
/// `\\server\share`. Si no hay prefijo, devuelve la ruta intacta.
pub fn normalize_resource_dir(path: &Path) -> PathBuf {
    let raw = path.to_string_lossy();
    let normalized = if let Some(rest) = raw.strip_prefix(r"\\?\UNC\") {
        format!(r"\\{rest}")
    } else if let Some(rest) = raw.strip_prefix(r"\\?\") {
        rest.to_string()
    } else if let Some(rest) = raw.strip_prefix("//?/UNC/") {
        format!(r"\\{rest}")
    } else if let Some(rest) = raw.strip_prefix("//?/") {
        rest.to_string()
    } else {
        return path.to_path_buf();
    };
    PathBuf::from(normalized)
}

/// Directorio `<resource_dir>/engine` si contiene el binario empaquetado
/// `laina-engine.exe`; `None` en modo desarrollo.
fn packaged_engine_dir(resource_dir: &Path) -> Option<PathBuf> {
    let engine_dir = resource_dir.join("engine");
    if engine_dir.join("laina-engine.exe").is_file() {
        Some(engine_dir)
    } else {
        None
    }
}

/// Variables que el host inyecta al motor empaquetado:
/// `LAINA_RESOURCES_DIR=<resource_dir>` y, si existe, `LAINA_NODE_BIN` apuntando
/// a `<resource_dir>/node/node.exe`. Nunca sobrescribe variables ya definidas en
/// el entorno padre ni toca `LAINA_DATA_DIR` / `LAINA_MODELS_DIR`.
pub fn packaged_env_overrides<F>(env: &F, resource_dir: Option<&Path>) -> Vec<(String, String)>
where
    F: Fn(&str) -> Option<String>,
{
    let Some(resource_dir) = resource_dir else {
        return Vec::new();
    };
    let normalized = normalize_resource_dir(resource_dir);
    if packaged_engine_dir(&normalized).is_none() {
        return Vec::new();
    }

    let mut vars = Vec::new();
    if non_empty_env(env, ENV_RESOURCES_DIR).is_none() {
        vars.push((
            ENV_RESOURCES_DIR.to_string(),
            normalized.to_string_lossy().to_string(),
        ));
    }
    let node_bin = normalized.join("node").join("node.exe");
    if non_empty_env(env, ENV_NODE_BIN).is_none() && node_bin.is_file() {
        vars.push((
            ENV_NODE_BIN.to_string(),
            node_bin.to_string_lossy().to_string(),
        ));
    }
    vars
}

/// Descubre `engine/` subiendo desde `current_dir` y `current_exe` buscando
/// `engine/pyproject.toml`. No usa rutas absolutas fijas.
pub fn discover_engine_dir<F>(
    env: &F,
    current_dir: Option<&Path>,
    current_exe: Option<&Path>,
) -> Option<PathBuf>
where
    F: Fn(&str) -> Option<String>,
{
    if let Some(dir) = non_empty_env(env, ENV_ENGINE_DIR) {
        let candidate = PathBuf::from(dir);
        if candidate.is_dir() {
            return Some(candidate);
        }
        return Some(candidate);
    }

    let mut starts: Vec<PathBuf> = Vec::new();
    if let Some(dir) = current_dir {
        starts.push(dir.to_path_buf());
    }
    if let Some(exe) = current_exe {
        if let Some(parent) = exe.parent() {
            starts.push(parent.to_path_buf());
        }
    }

    for start in starts {
        for ancestor in start.ancestors() {
            let engine_dir = ancestor.join("engine");
            if engine_dir.join("pyproject.toml").is_file() {
                return Some(engine_dir);
            }
        }
    }
    None
}

/// Resuelve el ejecutable/argumentos del motor con la precedencia documentada:
/// `LAINA_ENGINE_BIN` → `<resource_dir>/engine/laina-engine.exe` →
/// `LAINA_ENGINE_DIR`/descubrimiento del repo → `.venv` → `uv run`.
pub fn resolve_launch<F>(
    env: &F,
    current_dir: Option<&Path>,
    current_exe: Option<&Path>,
    resource_dir: Option<&Path>,
) -> Result<EngineLaunch, String>
where
    F: Fn(&str) -> Option<String>,
{
    // 1) Override explícito de binario.
    if let Some(bin) = non_empty_env(env, ENV_ENGINE_BIN) {
        let program = PathBuf::from(bin);
        if !program.exists() {
            return Err(format!(
                "{ENV_ENGINE_BIN} apunta a un archivo inexistente: {}",
                program.display()
            ));
        }
        let cwd = program.parent().map(|parent| parent.to_path_buf());
        return Ok(EngineLaunch {
            program,
            args: Vec::new(),
            cwd,
        });
    }

    // 2) Modo producción empaquetado: `<resource_dir>/engine/laina-engine.exe`.
    if let Some(resource_dir) = resource_dir {
        let normalized = normalize_resource_dir(resource_dir);
        if let Some(engine_dir) = packaged_engine_dir(&normalized) {
            return Ok(EngineLaunch {
                program: engine_dir.join("laina-engine.exe"),
                args: Vec::new(),
                cwd: Some(engine_dir),
            });
        }
    }

    // 3) LAINA_ENGINE_DIR explícito o descubrimiento relativo del repo.
    let engine_dir = if let Some(dir) = non_empty_env(env, ENV_ENGINE_DIR) {
        let candidate = PathBuf::from(dir);
        if !candidate.is_dir() {
            return Err(format!(
                "{ENV_ENGINE_DIR} apunta a un directorio inexistente: {}",
                candidate.display()
            ));
        }
        candidate
    } else {
        discover_engine_dir(env, current_dir, current_exe).ok_or_else(|| {
            format!(
                "No se encontró el directorio del motor. Define {ENV_ENGINE_DIR} o {ENV_ENGINE_BIN}."
            )
        })?
    };

    // 4) Intérprete del entorno virtual del proyecto si existe.
    let venv_python = [
        engine_dir.join(".venv").join("Scripts").join("python.exe"),
        engine_dir.join(".venv").join("bin").join("python"),
    ]
    .into_iter()
    .find(|candidate| candidate.is_file());
    if let Some(python) = venv_python {
        return Ok(EngineLaunch {
            program: python,
            args: vec!["-m".to_string(), "engine.api.server".to_string()],
            cwd: Some(engine_dir),
        });
    }

    // 5) Fallback con uv.
    let engine_dir_arg = engine_dir.to_string_lossy().to_string();
    Ok(EngineLaunch {
        program: PathBuf::from("uv"),
        args: vec![
            "run".to_string(),
            "--directory".to_string(),
            engine_dir_arg,
            "python".to_string(),
            "-m".to_string(),
            "engine.api.server".to_string(),
        ],
        cwd: Some(engine_dir),
    })
}

/// Token de sesión criptográfico de 32 bytes (64 caracteres hex).
pub fn generate_session_token() -> Result<String, String> {
    let mut bytes = [0u8; 32];
    getrandom::fill(&mut bytes)
        .map_err(|err| format!("No se pudo generar el token de sesión: {err}"))?;
    let mut token = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        use std::fmt::Write as _;
        let _ = write!(&mut token, "{byte:02x}");
    }
    Ok(token)
}

/// Extrae el puerto de la línea `engine.listening`; `None` si no coincide.
pub fn parse_listening_event(line: &str) -> Option<u16> {
    let value: serde_json::Value = serde_json::from_str(line.trim()).ok()?;
    if value.get("event")?.as_str()? != "engine.listening" {
        return None;
    }
    if value.get("host")?.as_str()? != LOOPBACK_HOST {
        return None;
    }
    let port = value.get("port")?.as_u64()?;
    if port == 0 || port > u16::MAX as u64 {
        return None;
    }
    Some(port as u16)
}

/// Sustituye cualquier aparición del token en texto destinado a logs.
pub fn redact_secret(text: &str, secret: &str) -> String {
    if secret.is_empty() {
        text.to_string()
    } else {
        text.replace(secret, "[REDACTED]")
    }
}

const MAX_STDERR_TAIL_CHARS: usize = 4000;

fn append_stderr_tail(buffer: &mut String, line: &str) {
    if !buffer.is_empty() {
        buffer.push('\n');
    }
    buffer.push_str(line);
    if buffer.len() > MAX_STDERR_TAIL_CHARS {
        let mut start = buffer.len() - MAX_STDERR_TAIL_CHARS;
        while start < buffer.len() && !buffer.is_char_boundary(start) {
            start += 1;
        }
        *buffer = format!("…{}", &buffer[start..]);
    }
}

fn stderr_snapshot(buffer: &Arc<Mutex<String>>) -> Option<String> {
    let content = buffer
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
        .trim()
        .to_string();
    if content.is_empty() {
        None
    } else {
        Some(content)
    }
}

fn with_stderr_details(message: String, stderr_tail: &Arc<Mutex<String>>) -> String {
    match stderr_snapshot(stderr_tail) {
        Some(details) => format!("{message}. Últimas líneas de stderr del motor:\n{details}"),
        None => message,
    }
}

/// Añade `<cwd>/src` a `PYTHONPATH` si el motor usa layout `src/` para que
/// `python -m engine.api.server` funcione aunque el venv no tenga el paquete instalado.
fn python_path_with_src(cwd: &Path) -> Option<String> {
    let src = cwd.join("src");
    if !src.join("engine").join("__init__.py").is_file() {
        return None;
    }
    let mut paths = vec![src];
    if let Some(existing) = std::env::var_os("PYTHONPATH") {
        paths.extend(std::env::split_paths(&existing));
    }
    std::env::join_paths(paths)
        .ok()
        .map(|joined| joined.to_string_lossy().to_string())
}

fn wait_for_listening(
    rx: &Receiver<String>,
    timeout: Duration,
    token: &str,
) -> Result<u16, String> {
    let deadline = Instant::now() + timeout;
    loop {
        let remaining = deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            return Err(format!(
                "Timeout de {} s esperando el evento engine.listening del motor",
                timeout.as_secs()
            ));
        }
        match rx.recv_timeout(remaining) {
            Ok(line) => {
                if let Some(port) = parse_listening_event(&line) {
                    return Ok(port);
                }
                eprintln!("[engine:stdout] {}", redact_secret(&line, token));
            }
            Err(RecvTimeoutError::Timeout) => {
                return Err(format!(
                    "Timeout de {} s esperando el evento engine.listening del motor",
                    timeout.as_secs()
                ));
            }
            Err(RecvTimeoutError::Disconnected) => {
                return Err(
                    "El motor terminó antes de anunciar engine.listening por stdout".to_string(),
                );
            }
        }
    }
}

fn http_client(timeout: Duration) -> Result<reqwest::blocking::Client, String> {
    reqwest::blocking::Client::builder()
        .no_proxy()
        .timeout(timeout)
        .build()
        .map_err(|err| format!("No se pudo crear el cliente HTTP local: {err}"))
}

fn wait_for_health(base_url: &str, timeout: Duration) -> Result<(), String> {
    let client = http_client(Duration::from_secs(2))?;
    let url = format!("{base_url}/health");
    let deadline = Instant::now() + timeout;
    loop {
        let last_error = match client.get(&url).send() {
            Ok(response) if response.status().is_success() => return Ok(()),
            Ok(response) => format!("GET /health respondió {}", response.status()),
            Err(err) => format!("GET /health falló: {err}"),
        };
        if Instant::now() >= deadline {
            return Err(format!(
                "El motor no respondió 200 OK en GET /health dentro de {} s ({last_error})",
                timeout.as_secs()
            ));
        }
        thread::sleep(Duration::from_millis(150));
    }
}

fn request_ordered_shutdown(base_url: &str, token: &str) {
    let Ok(client) = http_client(Duration::from_millis(1500)) else {
        return;
    };
    let url = format!("{base_url}/shutdown");
    let _ = client.post(&url).bearer_auth(token).send();
}

fn wait_child_exit(child: &mut Child, timeout: Duration) -> bool {
    let deadline = Instant::now() + timeout;
    loop {
        match child.try_wait() {
            Ok(Some(_)) => return true,
            Ok(None) => {}
            Err(_) => return false,
        }
        if Instant::now() >= deadline {
            return false;
        }
        thread::sleep(Duration::from_millis(50));
    }
}

struct EngineRuntime {
    connection: EngineConnection,
    child: Option<Child>,
    job: Option<WindowsJobObject>,
}

impl EngineRuntime {
    fn new() -> Self {
        Self {
            connection: EngineConnection::stopped(),
            child: None,
            job: None,
        }
    }
}

/// Gestor del proceso del motor. Seguro para compartir entre hilos/estado Tauri.
pub struct EngineManager {
    lifecycle: Mutex<()>,
    state: Mutex<EngineRuntime>,
    resource_dir: Mutex<Option<PathBuf>>,
    startup_timeout: Duration,
    shutdown_timeout: Duration,
}

impl Default for EngineManager {
    fn default() -> Self {
        Self::new()
    }
}

impl EngineManager {
    pub fn new() -> Self {
        Self::with_timeouts(DEFAULT_STARTUP_TIMEOUT, DEFAULT_SHUTDOWN_TIMEOUT)
    }

    pub fn with_timeouts(startup_timeout: Duration, shutdown_timeout: Duration) -> Self {
        Self {
            lifecycle: Mutex::new(()),
            state: Mutex::new(EngineRuntime::new()),
            resource_dir: Mutex::new(None),
            startup_timeout,
            shutdown_timeout,
        }
    }

    /// Registra el directorio de recursos de producción (`resource_dir()` de Tauri).
    /// Normaliza el prefijo extendido de Windows (`\\?\`) antes de almacenarlo.
    pub fn set_resource_dir(&self, resource_dir: PathBuf) {
        let normalized = normalize_resource_dir(&resource_dir);
        *self
            .resource_dir
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner()) = Some(normalized);
    }

    fn resource_dir_snapshot(&self) -> Option<PathBuf> {
        self.resource_dir
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
            .clone()
    }

    pub fn connection(&self) -> EngineConnection {
        self.state
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
            .connection
            .clone()
    }

    fn lock_lifecycle(&self) -> std::sync::MutexGuard<'_, ()> {
        self.lifecycle
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    fn set_error(&self, message: String) -> Result<EngineConnection, String> {
        eprintln!("[engine:error] {message}");
        let mut state = self
            .state
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        state.connection = EngineConnection {
            last_error: Some(message.clone()),
            status: STATUS_ERROR.to_string(),
            ..EngineConnection::stopped()
        };
        Err(message)
    }

    /// Lanza el motor en segundo plano (usado en `setup` para no bloquear la UI).
    pub fn start_in_background(self: &Arc<Self>) {
        let manager = Arc::clone(self);
        thread::spawn(move || {
            let _ = manager.start();
        });
    }

    /// Arranque completo (detiene cualquier instancia previa primero).
    pub fn start(&self) -> Result<EngineConnection, String> {
        let _guard = self.lock_lifecycle();
        self.stop_locked();
        self.start_locked()
    }

    /// Reinicio completo: apagado ordenado y nuevo arranque con la configuración actual.
    pub fn restart(&self) -> Result<EngineConnection, String> {
        let _guard = self.lock_lifecycle();
        self.stop_locked();
        self.start_locked()
    }

    fn start_locked(&self) -> Result<EngineConnection, String> {
        {
            let mut state = self
                .state
                .lock()
                .unwrap_or_else(|poisoned| poisoned.into_inner());
            state.connection = EngineConnection::starting();
        }

        let resolved = match config_store::resolve_runtime_config() {
            Ok(config) => config,
            Err(err) => return self.set_error(err),
        };
        let current_dir = std::env::current_dir().ok();
        let current_exe = std::env::current_exe().ok();
        let resource_dir = self.resource_dir_snapshot();
        let launch = match resolve_launch(
            &config_store::env_lookup,
            current_dir.as_deref(),
            current_exe.as_deref(),
            resource_dir.as_deref(),
        ) {
            Ok(launch) => launch,
            Err(err) => return self.set_error(err),
        };
        let token = match generate_session_token() {
            Ok(token) => token,
            Err(err) => return self.set_error(err),
        };

        let mut command = Command::new(&launch.program);
        command
            .args(&launch.args)
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        if let Some(cwd) = &launch.cwd {
            command.current_dir(cwd);
            if let Some(python_path) = python_path_with_src(cwd) {
                command.env("PYTHONPATH", python_path);
            }
        }
        eprintln!(
            "[engine] iniciando {} {} (cwd={})",
            launch.program.display(),
            if launch.args.is_empty() {
                String::new()
            } else {
                launch.args.join(" ")
            },
            launch
                .cwd
                .as_ref()
                .map(|cwd| cwd.display().to_string())
                .unwrap_or_else(|| "<heredado>".to_string())
        );
        for (key, value) in config_store::engine_env_overrides(&resolved) {
            command.env(key, value);
        }
        for (key, value) in
            packaged_env_overrides(&config_store::env_lookup, resource_dir.as_deref())
        {
            command.env(key, value);
        }
        command.env(ENV_SESSION_TOKEN, &token);
        let port_override = resolved
            .engine_port
            .clone()
            .unwrap_or_else(|| "0".to_string());
        command.env(ENV_ENGINE_PORT, port_override);

        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            command.creation_flags(CREATE_NO_WINDOW);
        }

        let job = match WindowsJobObject::new() {
            Ok(job) => job,
            Err(err) => {
                return self.set_error(format!("No se pudo crear el Windows Job Object: {err}"))
            }
        };

        let mut child = match command.spawn() {
            Ok(child) => child,
            Err(err) => {
                return self.set_error(format!(
                    "No se pudo iniciar el motor ({}): {err}",
                    launch.program.display()
                ))
            }
        };

        // Asignación inmediata al Job Object: si falla, no dejamos el hijo huérfano.
        if let Err(err) = job.assign_process(&child) {
            let _ = child.kill();
            let _ = child.wait();
            return self.set_error(format!(
                "No se pudo asignar el motor al Windows Job Object: {err}"
            ));
        }

        let stdout = child.stdout.take();
        let stderr = child.stderr.take();
        let stderr_tail = Arc::new(Mutex::new(String::new()));
        let (tx, rx) = mpsc::channel::<String>();
        if let Some(stdout) = stdout {
            let token_for_log = token.clone();
            thread::spawn(move || {
                for line in BufReader::new(stdout).lines().map_while(Result::ok) {
                    if tx.send(line.clone()).is_err() {
                        // Handshake ya recibido: drenamos y registramos redactado.
                        eprintln!(
                            "[engine:stdout] {}",
                            redact_secret(&line, &token_for_log)
                        );
                    }
                }
            });
        }
        if let Some(stderr) = stderr {
            let token_for_log = token.clone();
            let stderr_tail = Arc::clone(&stderr_tail);
            thread::spawn(move || {
                for line in BufReader::new(stderr).lines().map_while(Result::ok) {
                    let redacted = redact_secret(&line, &token_for_log);
                    eprintln!("[engine:stderr] {redacted}");
                    if let Ok(mut buffer) = stderr_tail.lock() {
                        append_stderr_tail(&mut buffer, &redacted);
                    }
                }
            });
        }

        let port = match wait_for_listening(&rx, self.startup_timeout, &token) {
            Ok(port) => port,
            Err(message) => {
                drop(rx);
                let _ = child.kill();
                let _ = child.wait();
                // Pequeña espera para que el hilo lector de stderr capture el traceback final.
                thread::sleep(Duration::from_millis(50));
                drop(job);
                return self.set_error(with_stderr_details(message, &stderr_tail));
            }
        };
        // El hilo lector sigue drenando stdout y ya loguea redactado.
        drop(rx);

        let base_url = format!("http://{LOOPBACK_HOST}:{port}");
        if let Err(message) = wait_for_health(&base_url, self.startup_timeout) {
            let _ = child.kill();
            let _ = child.wait();
            thread::sleep(Duration::from_millis(50));
            drop(job);
            return self.set_error(with_stderr_details(message, &stderr_tail));
        }

        let connection = EngineConnection {
            base_url,
            ws_url: format!("ws://{LOOPBACK_HOST}:{port}/ws/events"),
            token,
            port,
            status: STATUS_READY.to_string(),
            last_error: None,
        };

        {
            let mut state = self
                .state
                .lock()
                .unwrap_or_else(|poisoned| poisoned.into_inner());
            state.connection = connection.clone();
            state.child = Some(child);
            state.job = Some(job);
        }
        Ok(connection)
    }

    /// Apagado ordenado e idempotente del motor.
    pub fn shutdown(&self) {
        let _guard = self.lock_lifecycle();
        self.stop_locked();
    }

    fn stop_locked(&self) {
        let (child, job, base_url, token) = {
            let mut state = self
                .state
                .lock()
                .unwrap_or_else(|poisoned| poisoned.into_inner());
            let child = state.child.take();
            let job = state.job.take();
            let base_url = state.connection.base_url.clone();
            let token = state.connection.token.clone();
            state.connection = EngineConnection::stopped();
            (child, job, base_url, token)
        };

        if let Some(mut child) = child {
            if !base_url.is_empty() && !token.is_empty() {
                request_ordered_shutdown(&base_url, &token);
            }
            let exited = wait_child_exit(&mut child, self.shutdown_timeout);
            if !exited {
                let _ = child.kill();
                let _ = child.wait();
            }
        }

        // Al soltar el Job Object, Windows elimina cualquier descendiente restante.
        drop(job);
    }
}

impl Drop for EngineManager {
    fn drop(&mut self) {
        let _guard = self
            .lifecycle
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        self.stop_locked();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn map_env(pairs: &[(&str, &str)]) -> impl Fn(&str) -> Option<String> {
        let owned: Vec<(String, String)> = pairs
            .iter()
            .map(|(k, v)| (k.to_string(), v.to_string()))
            .collect();
        move |key| {
            owned
                .iter()
                .find(|(k, _)| k == key)
                .map(|(_, v)| v.clone())
        }
    }

    fn temp_dir(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "laina-engine-test-{}-{}",
            std::process::id(),
            name
        ));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn parse_listening_event_accepts_valid_line() {
        let line = r#"{"event":"engine.listening","host":"127.0.0.1","port":54321}"#;
        assert_eq!(parse_listening_event(line), Some(54321));
        // Admite espacios y líneas extra alrededor.
        let spaced = r#"  {"event": "engine.listening", "host": "127.0.0.1", "port": 8765, "extra": true}  "#;
        assert_eq!(parse_listening_event(spaced), Some(8765));
    }

    #[test]
    fn parse_listening_event_rejects_non_handshake_lines() {
        assert_eq!(parse_listening_event("INFO: iniciando servidor"), None);
        assert_eq!(parse_listening_event(""), None);
        assert_eq!(
            parse_listening_event(r#"{"event":"other","host":"127.0.0.1","port":5000}"#),
            None
        );
        assert_eq!(
            parse_listening_event(r#"{"event":"engine.listening","host":"0.0.0.0","port":5000}"#),
            None
        );
        assert_eq!(
            parse_listening_event(r#"{"event":"engine.listening","host":"127.0.0.1","port":0}"#),
            None
        );
        assert_eq!(
            parse_listening_event(r#"{"event":"engine.listening","host":"127.0.0.1","port":70000}"#),
            None
        );
        assert_eq!(
            parse_listening_event(r#"{"event":"engine.listening","host":"127.0.0.1"}"#),
            None
        );
    }

    #[test]
    fn session_token_is_32_random_bytes_hex() {
        let first = generate_session_token().unwrap();
        let second = generate_session_token().unwrap();
        assert_eq!(first.len(), 64);
        assert!(first.chars().all(|c| c.is_ascii_hexdigit()));
        assert_ne!(first, second);
    }

    #[test]
    fn redact_secret_hides_token_in_logs() {
        let token = "secreto-super-largo";
        let line = format!("debug token={token} fin");
        let redacted = redact_secret(&line, token);
        assert!(!redacted.contains(token));
        assert!(redacted.contains("[REDACTED]"));
    }

    #[test]
    fn resolve_launch_prefers_engine_bin_hook() {
        let dir = temp_dir("bin-hook");
        let bin = dir.join("laina-engine.exe");
        std::fs::write(&bin, b"fake").unwrap();
        let bin_str = bin.to_string_lossy().to_string();
        let launch = resolve_launch(
            &map_env(&[(ENV_ENGINE_BIN, bin_str.as_str())]),
            None,
            None,
            None,
        )
        .unwrap();
        assert_eq!(launch.program, bin);
        assert!(launch.args.is_empty());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn resolve_launch_discovers_repo_and_prefers_venv_python() {
        let root = temp_dir("discovery");
        let engine_dir = root.join("engine");
        std::fs::create_dir_all(engine_dir.join(".venv").join("Scripts")).unwrap();
        std::fs::write(engine_dir.join("pyproject.toml"), "[project]\nname='x'\n").unwrap();
        let venv_python = engine_dir.join(".venv").join("Scripts").join("python.exe");
        std::fs::write(&venv_python, b"fake").unwrap();
        let nested = root.join("app-desktop").join("src-tauri");
        std::fs::create_dir_all(&nested).unwrap();

        let launch = resolve_launch(&map_env(&[]), Some(&nested), None, None).unwrap();
        assert_eq!(launch.program, venv_python);
        assert_eq!(
            launch.args,
            vec!["-m".to_string(), "engine.api.server".to_string()]
        );
        assert_eq!(launch.cwd.as_deref(), Some(engine_dir.as_path()));

        // Sin .venv cae al fallback `uv run --directory <engine_dir>`.
        std::fs::remove_dir_all(engine_dir.join(".venv")).unwrap();
        let launch = resolve_launch(&map_env(&[]), Some(&nested), None, None).unwrap();
        assert_eq!(launch.program, PathBuf::from("uv"));
        assert_eq!(launch.args[0], "run");
        assert_eq!(launch.args[1], "--directory");
        assert_eq!(launch.args[2], engine_dir.to_string_lossy());
        assert_eq!(launch.args[3], "python");
        assert_eq!(launch.args[4], "-m");
        assert_eq!(launch.args[5], "engine.api.server");

        let _ = std::fs::remove_dir_all(&root);
    }

    #[test]
    fn resolve_launch_respects_engine_dir_override() {
        let root = temp_dir("engine-dir-override");
        let engine_dir = root.join("custom-engine");
        std::fs::create_dir_all(&engine_dir).unwrap();
        let dir_str = engine_dir.to_string_lossy().to_string();
        let launch = resolve_launch(
            &map_env(&[(ENV_ENGINE_DIR, dir_str.as_str())]),
            None,
            None,
            None,
        )
        .unwrap();
        assert_eq!(launch.program, PathBuf::from("uv"));
        assert_eq!(launch.args[2], dir_str);
        assert_eq!(launch.cwd.as_deref(), Some(engine_dir.as_path()));
        let _ = std::fs::remove_dir_all(&root);
    }

    #[test]
    fn resolve_launch_errors_when_engine_not_found() {
        let err = resolve_launch(&map_env(&[]), None, None, None).unwrap_err();
        assert!(err.contains(ENV_ENGINE_DIR) || err.contains(ENV_ENGINE_BIN));
    }

    fn create_packaged_resource_dir(name: &str, with_node: bool) -> PathBuf {
        let resource = temp_dir(name);
        let engine_dir = resource.join("engine");
        std::fs::create_dir_all(&engine_dir).unwrap();
        std::fs::write(engine_dir.join("laina-engine.exe"), b"fake").unwrap();
        if with_node {
            let node_dir = resource.join("node");
            std::fs::create_dir_all(&node_dir).unwrap();
            std::fs::write(node_dir.join("node.exe"), b"fake").unwrap();
        }
        resource
    }

    fn env_value(pairs: &[(String, String)], key: &str) -> Option<String> {
        pairs.iter().find(|(k, _)| k == key).map(|(_, v)| v.clone())
    }

    #[test]
    fn normalize_resource_dir_strips_windows_extended_prefix() {
        assert_eq!(
            normalize_resource_dir(Path::new(r"\\?\C:\Program Files\Laina Studio")),
            PathBuf::from(r"C:\Program Files\Laina Studio")
        );
        assert_eq!(
            normalize_resource_dir(Path::new(r"\\?\UNC\server\share\Laina")),
            PathBuf::from(r"\\server\share\Laina")
        );
        assert_eq!(
            normalize_resource_dir(Path::new(r"C:\Program Files\Laina Studio")),
            PathBuf::from(r"C:\Program Files\Laina Studio")
        );
    }

    #[test]
    fn set_resource_dir_normalizes_extended_prefix() {
        let manager = EngineManager::new();
        manager.set_resource_dir(PathBuf::from(r"\\?\C:\Laina\resources"));
        let stored = manager
            .resource_dir
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
            .clone();
        assert_eq!(stored, Some(PathBuf::from(r"C:\Laina\resources")));
    }

    #[test]
    fn resolve_launch_prefers_resource_dir_packaged_engine() {
        let resource = create_packaged_resource_dir("packaged", false);
        let expected_engine_dir = resource.join("engine");
        let launch = resolve_launch(
            &map_env(&[(ENV_ENGINE_DIR, r"C:\no-existe")]),
            None,
            None,
            Some(&resource),
        )
        .unwrap();
        assert_eq!(launch.program, expected_engine_dir.join("laina-engine.exe"));
        assert!(launch.args.is_empty());
        assert_eq!(launch.cwd.as_deref(), Some(expected_engine_dir.as_path()));

        // LAINA_ENGINE_BIN mantiene la máxima precedencia sobre resource_dir.
        let override_dir = temp_dir("packaged-override-bin");
        let override_bin = override_dir.join("laina-engine-custom.exe");
        std::fs::write(&override_bin, b"fake").unwrap();
        let bin_str = override_bin.to_string_lossy().to_string();
        let launch = resolve_launch(
            &map_env(&[(ENV_ENGINE_BIN, bin_str.as_str())]),
            None,
            None,
            Some(&resource),
        )
        .unwrap();
        assert_eq!(launch.program, override_bin);
        assert_eq!(launch.cwd.as_deref(), Some(override_dir.as_path()));

        let _ = std::fs::remove_dir_all(&resource);
        let _ = std::fs::remove_dir_all(&override_dir);
    }

    #[test]
    fn resolve_launch_falls_back_to_dev_when_resource_dir_lacks_packaged_engine() {
        let resource = temp_dir("packaged-missing-engine");
        let node_dir = resource.join("node");
        std::fs::create_dir_all(&node_dir).unwrap();
        std::fs::write(node_dir.join("node.exe"), b"fake").unwrap();

        let root = temp_dir("packaged-fallback-dev");
        let engine_dir = root.join("engine");
        std::fs::create_dir_all(engine_dir.join(".venv").join("Scripts")).unwrap();
        std::fs::write(engine_dir.join("pyproject.toml"), "[project]\nname='x'\n").unwrap();
        let venv_python = engine_dir.join(".venv").join("Scripts").join("python.exe");
        std::fs::write(&venv_python, b"fake").unwrap();
        let nested = root.join("app-desktop").join("src-tauri");
        std::fs::create_dir_all(&nested).unwrap();

        let launch = resolve_launch(&map_env(&[]), Some(&nested), None, Some(&resource)).unwrap();
        assert_eq!(launch.program, venv_python);
        assert_eq!(
            launch.args,
            vec!["-m".to_string(), "engine.api.server".to_string()]
        );
        assert_eq!(launch.cwd.as_deref(), Some(engine_dir.as_path()));

        let _ = std::fs::remove_dir_all(&resource);
        let _ = std::fs::remove_dir_all(&root);
    }

    #[test]
    fn packaged_env_overrides_inject_resources_and_node_without_overwriting_parent_env() {
        let resource = create_packaged_resource_dir("env-packaged", true);
        let overrides = packaged_env_overrides(&map_env(&[]), Some(&resource));
        assert_eq!(
            env_value(&overrides, ENV_RESOURCES_DIR),
            Some(resource.to_string_lossy().to_string())
        );
        assert_eq!(
            env_value(&overrides, ENV_NODE_BIN),
            Some(
                resource
                    .join("node")
                    .join("node.exe")
                    .to_string_lossy()
                    .to_string()
            )
        );
        assert_eq!(overrides.len(), 2);
        assert!(env_value(&overrides, config_store::ENV_DATA_DIR).is_none());
        assert!(env_value(&overrides, config_store::ENV_MODELS_DIR).is_none());

        // Los overrides ya fijados en el entorno padre no se pisan.
        let parent_env = map_env(&[
            (ENV_RESOURCES_DIR, r"D:\recursos"),
            (ENV_NODE_BIN, r"D:\node\node.exe"),
        ]);
        assert!(packaged_env_overrides(&parent_env, Some(&resource)).is_empty());

        // Sin node.exe solo se inyecta LAINA_RESOURCES_DIR.
        std::fs::remove_file(resource.join("node").join("node.exe")).unwrap();
        let overrides = packaged_env_overrides(&map_env(&[]), Some(&resource));
        assert_eq!(overrides.len(), 1);
        assert_eq!(
            env_value(&overrides, ENV_RESOURCES_DIR),
            Some(resource.to_string_lossy().to_string())
        );
        assert!(env_value(&overrides, ENV_NODE_BIN).is_none());

        let _ = std::fs::remove_dir_all(&resource);
    }

    #[test]
    fn packaged_env_overrides_only_apply_in_packaged_mode() {
        let resource = temp_dir("env-dev");
        let node_dir = resource.join("node");
        std::fs::create_dir_all(&node_dir).unwrap();
        std::fs::write(node_dir.join("node.exe"), b"fake").unwrap();

        assert!(packaged_env_overrides(&map_env(&[]), Some(&resource)).is_empty());
        assert!(packaged_env_overrides(&map_env(&[]), None).is_empty());

        let _ = std::fs::remove_dir_all(&resource);
    }
}
