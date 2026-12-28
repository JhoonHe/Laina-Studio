//! Pruebas de integración del ciclo de vida Rust ↔ motor FastAPI real.
//!
//! - `engine_manager_lifecycle_handshake_health_ordered_shutdown_and_wal`:
//!   `EngineManager` arranca el motor real (`python -m engine.api.server`) con
//!   `LAINA_DATA_DIR` temporal, puerto dinámico `127.0.0.1:0` y token aislado,
//!   valida el handshake `engine.listening` + `GET /health`, crea un proyecto
//!   por REST, apaga con `POST /shutdown` (`EngineManager::shutdown`) y
//!   comprueba la persistencia SQLite en modo WAL.
//! - `abrupt_job_object_close_leaves_zero_orphan_engine_processes`:
//!   lanza el motor real asignado a un `WindowsJobObject`
//!   (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`), valida handshake + `/health` y
//!   suelta el Job Object sin `POST /shutdown`, verificando que el proceso del
//!   motor termina (0 huérfanos) y el puerto deja de responder.

use std::fs;
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::mpsc;
use std::sync::Mutex;
use std::thread;
use std::time::{Duration, Instant};

use laina_studio_lib::engine_manager::{
    generate_session_token, parse_listening_event, resolve_launch, EngineManager, LOOPBACK_HOST,
    STATUS_READY, STATUS_STOPPED,
};
use laina_studio_lib::job_object::WindowsJobObject;
use serde_json::Value;

/// Las pruebas modifican variables de entorno del proceso (precedencia de
/// configuración del host); se serializan para evitar carreras entre hilos.
static ENV_LOCK: Mutex<()> = Mutex::new(());

struct EnvGuard {
    saved: Vec<(String, Option<std::ffi::OsString>)>,
}

impl EnvGuard {
    fn new() -> Self {
        Self { saved: Vec::new() }
    }

    fn set(&mut self, key: &str, value: impl AsRef<std::ffi::OsStr>) {
        if !self.saved.iter().any(|(saved, _)| saved == key) {
            self.saved.push((key.to_string(), std::env::var_os(key)));
        }
        std::env::set_var(key, value);
    }
}

impl Drop for EnvGuard {
    fn drop(&mut self) {
        for (key, value) in self.saved.drain(..) {
            match value {
                Some(value) => std::env::set_var(&key, value),
                None => std::env::remove_var(&key),
            }
        }
    }
}

fn engine_dir() -> PathBuf {
    let path = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("..")
        .join("..")
        .join("engine");
    fs::canonicalize(&path).unwrap_or(path)
}

fn temp_root(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!(
        "laina-engine-lifecycle-{}-{}",
        std::process::id(),
        name
    ));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).unwrap();
    dir
}

fn http_client() -> reqwest::blocking::Client {
    reqwest::blocking::Client::builder()
        .no_proxy()
        .timeout(Duration::from_secs(5))
        .build()
        .expect("crear cliente HTTP local")
}

fn wait_for_health(base_url: &str, timeout: Duration) -> Value {
    let client = http_client();
    let deadline = Instant::now() + timeout;
    loop {
        let last_error = match client.get(format!("{base_url}/health")).send() {
            Ok(response) if response.status().is_success() => {
                return response.json::<Value>().expect("JSON de /health");
            }
            Ok(response) => format!("HTTP {}", response.status()),
            Err(err) => err.to_string(),
        };
        if Instant::now() >= deadline {
            panic!("GET /health no respondió 200 en {timeout:?}: {last_error}");
        }
        thread::sleep(Duration::from_millis(100));
    }
}

fn query_sqlite_with_python(
    engine_dir: &Path,
    db_path: &Path,
    project_id: &str,
) -> (String, i64) {
    let script = concat!(
        "import sqlite3, sys\n",
        "c = sqlite3.connect(sys.argv[1])\n",
        "print(c.execute('PRAGMA journal_mode').fetchone()[0])\n",
        "print(c.execute('SELECT COUNT(*) FROM projects WHERE id = ?', (sys.argv[2],)).fetchone()[0])\n",
        "c.close()\n",
    );
    let venv_python = if cfg!(windows) {
        engine_dir.join(".venv").join("Scripts").join("python.exe")
    } else {
        engine_dir.join(".venv").join("bin").join("python")
    };
    let output = if venv_python.is_file() {
        Command::new(&venv_python)
            .arg("-c")
            .arg(script)
            .arg(db_path)
            .arg(project_id)
            .output()
            .expect("ejecutar python del venv para consultar SQLite")
    } else {
        Command::new("uv")
            .arg("run")
            .arg("--directory")
            .arg(engine_dir)
            .arg("python")
            .arg("-c")
            .arg(script)
            .arg(db_path)
            .arg(project_id)
            .output()
            .expect("ejecutar uv run python para consultar SQLite")
    };
    assert!(
        output.status.success(),
        "La consulta SQLite falló: {}",
        String::from_utf8_lossy(&output.stderr)
    );
    let stdout = String::from_utf8_lossy(&output.stdout);
    let mut lines = stdout.lines();
    let mode = lines.next().unwrap_or_default().trim().to_string();
    let count = lines
        .next()
        .unwrap_or_default()
        .trim()
        .parse::<i64>()
        .unwrap_or(-1);
    (mode, count)
}

#[test]
fn engine_manager_lifecycle_handshake_health_ordered_shutdown_and_wal() {
    let _lock = ENV_LOCK.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
    let root = temp_root("graceful");
    let data_dir = root.join("data");
    fs::create_dir_all(&data_dir).unwrap();
    let engine_dir = engine_dir();

    let mut env = EnvGuard::new();
    env.set("LAINA_ENGINE_DIR", &engine_dir);
    env.set("LAINA_DATA_DIR", &data_dir);
    env.set("LAINA_MODELS_DIR", root.join("models"));
    env.set("HF_HOME", root.join("hf-cache"));

    let manager = EngineManager::with_timeouts(Duration::from_secs(30), Duration::from_secs(8));
    let connection = manager.start().expect("el motor real debe arrancar");

    assert_eq!(connection.status, STATUS_READY);
    assert!(connection.port > 0);
    assert_eq!(
        connection.base_url,
        format!("http://{LOOPBACK_HOST}:{}", connection.port)
    );
    assert_eq!(
        connection.ws_url,
        format!("ws://{LOOPBACK_HOST}:{}/ws/events", connection.port)
    );
    assert_eq!(connection.token.len(), 64);
    assert!(connection.token.chars().all(|c| c.is_ascii_hexdigit()));
    assert!(connection.last_error.is_none());

    // Handshake HTTP real: GET /health sin token (endpoint de salud público).
    let health = wait_for_health(&connection.base_url, Duration::from_secs(5));
    assert_eq!(health["schema_version"], "1.0.0");
    assert_eq!(health["data_dir_ready"], true);

    // Persistimos un proyecto por REST autenticado antes del apagado ordenado.
    let client = http_client();
    let create = client
        .post(format!("{}/projects", connection.base_url))
        .bearer_auth(&connection.token)
        .json(&serde_json::json!({
            "topic": "Ciclo de vida ordenado del motor",
            "title": "Prueba WAL",
            "stylePack": "editorial",
            "targetDurationSec": 40,
            "fps": 30
        }))
        .send()
        .expect("POST /projects");
    assert_eq!(create.status(), 201);
    let project: Value = create.json().expect("JSON de proyecto");
    let project_id = project["id"].as_str().expect("id de proyecto").to_string();

    let db_path = data_dir.join("laina.sqlite3");
    let header_before = fs::read(&db_path).expect("leer laina.sqlite3");
    assert!(header_before.starts_with(b"SQLite format 3\0"));
    // Bytes 18 y 19 del header SQLite = 2,2 indica persistencia de journal_mode=WAL.
    assert_eq!((header_before[18], header_before[19]), (2, 2));

    // Apagado ordenado: POST /shutdown + espera de salida + checkpoint WAL.
    manager.shutdown();
    assert_eq!(manager.connection().status, STATUS_STOPPED);

    let after = client.get(format!("{}/health", connection.base_url)).send();
    assert!(
        after.is_err(),
        "el motor debía dejar de escuchar tras POST /shutdown"
    );

    let wal_path = data_dir.join("laina.sqlite3-wal");
    if wal_path.exists() {
        assert_eq!(
            fs::metadata(&wal_path).unwrap().len(),
            0,
            "wal_checkpoint(TRUNCATE) debe dejar el archivo -wal vacío"
        );
    }

    let header_after = fs::read(&db_path).expect("releer laina.sqlite3 tras apagado");
    assert_eq!((header_after[18], header_after[19]), (2, 2));

    let (journal_mode, project_count) =
        query_sqlite_with_python(&engine_dir, &db_path, &project_id);
    assert_eq!(journal_mode.to_lowercase(), "wal");
    assert_eq!(
        project_count, 1,
        "el proyecto creado debe persistir en SQLite tras el apagado ordenado"
    );

    let _ = fs::remove_dir_all(&root);
}

#[cfg(windows)]
#[test]
fn abrupt_job_object_close_leaves_zero_orphan_engine_processes() {
    use std::os::windows::process::CommandExt;

    const CREATE_NO_WINDOW: u32 = 0x0800_0000;

    let _lock = ENV_LOCK.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
    let root = temp_root("abrupt");
    let data_dir = root.join("data");
    fs::create_dir_all(&data_dir).unwrap();
    let engine_dir = engine_dir();

    let mut env = EnvGuard::new();
    env.set("LAINA_ENGINE_DIR", &engine_dir);
    env.set("LAINA_DATA_DIR", &data_dir);
    env.set("LAINA_MODELS_DIR", root.join("models"));
    env.set("HF_HOME", root.join("hf-cache"));

    let launch = resolve_launch(
        &|key| std::env::var(key).ok(),
        Some(&engine_dir),
        None,
        None,
    )
    .expect("resolver lanzamiento del motor");
    let token = generate_session_token().expect("token de sesión");

    // Igual que el host Rust: crear Job Object y asignar el hijo justo tras spawn.
    let job = WindowsJobObject::new().expect("crear WindowsJobObject");
    let mut child = Command::new(&launch.program)
        .args(&launch.args)
        .current_dir(launch.cwd.as_deref().unwrap_or(&engine_dir))
        .env("LAINA_SESSION_TOKEN", &token)
        .env("LAINA_ENGINE_PORT", "0")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .creation_flags(CREATE_NO_WINDOW)
        .spawn()
        .expect("spawn del motor real");
    let pid = child.id();
    job.assign_process(&child)
        .expect("asignar proceso del motor al Job Object");

    let stdout = child.stdout.take().expect("stdout del motor");
    let stderr = child.stderr.take().expect("stderr del motor");
    let (tx, rx) = mpsc::channel::<String>();
    thread::spawn(move || {
        for line in BufReader::new(stdout).lines().map_while(Result::ok) {
            let _ = tx.send(line);
        }
    });
    let stderr_lines = std::sync::Arc::new(Mutex::new(String::new()));
    let stderr_sink = std::sync::Arc::clone(&stderr_lines);
    thread::spawn(move || {
        for line in BufReader::new(stderr).lines().map_while(Result::ok) {
            if let Ok(mut buffer) = stderr_sink.lock() {
                buffer.push_str(&line);
                buffer.push('\n');
            }
        }
    });

    // Handshake por stdout (`engine.listening`).
    let port = {
        let deadline = Instant::now() + Duration::from_secs(30);
        loop {
            let remaining = deadline.saturating_duration_since(Instant::now());
            assert!(
                !remaining.is_zero(),
                "Timeout esperando engine.listening. stderr={}",
                stderr_lines.lock().map(|s| s.clone()).unwrap_or_default()
            );
            match rx.recv_timeout(remaining.min(Duration::from_millis(500))) {
                Ok(line) => {
                    if let Some(port) = parse_listening_event(&line) {
                        break port;
                    }
                }
                Err(mpsc::RecvTimeoutError::Timeout) => continue,
                Err(mpsc::RecvTimeoutError::Disconnected) => {
                    panic!(
                        "El motor terminó antes del handshake. stderr={}",
                        stderr_lines.lock().map(|s| s.clone()).unwrap_or_default()
                    );
                }
            }
        }
    };
    let base_url = format!("http://{LOOPBACK_HOST}:{port}");
    let health = wait_for_health(&base_url, Duration::from_secs(10));
    assert_eq!(health["data_dir_ready"], true);

    // Cierre abrupto: soltar el Job Object sin POST /shutdown.
    drop(job);

    let deadline = Instant::now() + Duration::from_secs(5);
    let mut exited = false;
    while Instant::now() < deadline {
        match child.try_wait().expect("try_wait del motor") {
            Some(_status) => {
                // Windows termina el proceso al cerrar el último handle del Job
                // Object con KILL_ON_JOB_CLOSE (el código de salida depende del
                // SO; lo relevante es la terminación inmediata sin /shutdown).
                exited = true;
                break;
            }
            None => thread::sleep(Duration::from_millis(50)),
        }
    }
    if !exited {
        let _ = child.kill();
        let _ = child.wait();
        panic!("El proceso del motor (PID {pid}) quedó huérfano tras soltar el Job Object");
    }

    // Verificación independiente: el PID ya no aparece en tasklist.
    let tasklist = Command::new("tasklist")
        .args([
            "/FI",
            &format!("PID eq {pid}"),
            "/NH",
            "/FO",
            "CSV",
        ])
        .output()
        .expect("ejecutar tasklist");
    let tasklist_text = String::from_utf8_lossy(&tasklist.stdout);
    assert!(
        !tasklist_text.contains(&format!("\"{pid}\"")),
        "PID {pid} sigue presente en tasklist: {tasklist_text}"
    );

    // El puerto del motor ya no responde.
    let client = http_client();
    assert!(
        client.get(format!("{base_url}/health")).send().is_err(),
        "el motor debe estar cerrado tras liberar el Job Object"
    );

    let _ = fs::remove_dir_all(&root);
}
