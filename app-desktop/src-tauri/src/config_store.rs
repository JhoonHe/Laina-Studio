//! Persistencia de configuración de escritorio y resolución con precedencia estricta.
//!
//! - Rutas no secretas: `%LOCALAPPDATA%\LainaStudio\desktop-settings.json`
//!   (resuelto dinámicamente desde el entorno; cero rutas fijas en código).
//! - `GEMINI_API_KEY`: opcionalmente en Windows Credential Manager
//!   (`service = "LainaStudio"`, `user = "gemini_api_key"`). Nunca se escribe
//!   en `desktop-settings.json`, logs ni respuestas IPC.
//! - Precedencia: variable de entorno explícita del proceso padre >
//!   `desktop-settings.json` / Credential Manager > defaults del motor.

use std::fs;
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

pub const ENV_DATA_DIR: &str = "LAINA_DATA_DIR";
pub const ENV_MODELS_DIR: &str = "LAINA_MODELS_DIR";
pub const ENV_HF_HOME: &str = "HF_HOME";
pub const ENV_GEMINI_MODEL: &str = "LAINA_GEMINI_MODEL";
pub const ENV_GEMINI_TIMEOUT: &str = "LAINA_GEMINI_TIMEOUT_SEC";
pub const ENV_GEMINI_API_KEY: &str = "GEMINI_API_KEY";
pub const ENV_ENGINE_PORT: &str = "LAINA_ENGINE_PORT";

pub const KEYRING_SERVICE: &str = "LainaStudio";
pub const KEYRING_GEMINI_USER: &str = "gemini_api_key";

pub const SETTINGS_DIR_NAME: &str = "LainaStudio";
pub const SETTINGS_FILE_NAME: &str = "desktop-settings.json";

/// Overrides no secretos persistidos en `desktop-settings.json`.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(default)]
pub struct DesktopSettings {
    #[serde(rename = "LAINA_DATA_DIR", skip_serializing_if = "Option::is_none")]
    pub laina_data_dir: Option<String>,
    #[serde(rename = "LAINA_MODELS_DIR", skip_serializing_if = "Option::is_none")]
    pub laina_models_dir: Option<String>,
    #[serde(rename = "HF_HOME", skip_serializing_if = "Option::is_none")]
    pub hf_home: Option<String>,
    #[serde(rename = "LAINA_GEMINI_MODEL", skip_serializing_if = "Option::is_none")]
    pub laina_gemini_model: Option<String>,
    #[serde(rename = "LAINA_GEMINI_TIMEOUT_SEC", skip_serializing_if = "Option::is_none")]
    pub laina_gemini_timeout_sec: Option<String>,
}

/// Origen efectivo de un valor de configuración.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, Default)]
#[serde(rename_all = "snake_case")]
pub enum ConfigSource {
    #[default]
    Default,
    Env,
    File,
    CredentialManager,
}

/// Configuración resuelta (uso interno; `gemini_api_key` nunca se serializa a IPC/log).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ResolvedConfig {
    pub laina_data_dir: String,
    pub laina_models_dir: Option<String>,
    pub hf_home: Option<String>,
    pub laina_gemini_model: Option<String>,
    pub laina_gemini_timeout_sec: Option<String>,
    pub gemini_api_key: Option<String>,
    pub engine_port: Option<String>,
    pub sources: ConfigSources,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ConfigSources {
    pub laina_data_dir: ConfigSource,
    pub laina_models_dir: ConfigSource,
    pub hf_home: ConfigSource,
    pub laina_gemini_model: ConfigSource,
    pub laina_gemini_timeout_sec: ConfigSource,
    pub gemini_api_key: ConfigSource,
}

/// Entrada de `save_desktop_config`.
///
/// - Campos de ruta: `Some(valor)` guarda el override (recortado); `Some("")`
///   lo elimina; `None` no lo modifica.
/// - `gemini_api_key`: `Some(valor)` lo guarda en Credential Manager;
///   `Some("")` lo elimina; `None` no lo modifica.
/// - `clear_gemini_api_key`: `Some(true)` elimina la clave almacenada.
#[derive(Debug, Clone, Default, Deserialize, Serialize)]
#[serde(default)]
pub struct DesktopConfigInput {
    #[serde(alias = "LAINA_DATA_DIR")]
    pub laina_data_dir: Option<String>,
    #[serde(alias = "LAINA_MODELS_DIR")]
    pub laina_models_dir: Option<String>,
    #[serde(alias = "HF_HOME")]
    pub hf_home: Option<String>,
    #[serde(alias = "LAINA_GEMINI_MODEL")]
    pub laina_gemini_model: Option<String>,
    #[serde(alias = "LAINA_GEMINI_TIMEOUT_SEC")]
    pub laina_gemini_timeout_sec: Option<String>,
    #[serde(alias = "GEMINI_API_KEY")]
    pub gemini_api_key: Option<String>,
    pub clear_gemini_api_key: Option<bool>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct EffectiveDesktopConfig {
    pub laina_data_dir: String,
    pub laina_models_dir: Option<String>,
    pub hf_home: Option<String>,
    pub laina_gemini_model: Option<String>,
    pub laina_gemini_timeout_sec: Option<String>,
}

/// Salida segura de `get_desktop_config`: jamás incluye el valor de la clave.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct DesktopConfigView {
    pub overrides: DesktopSettings,
    pub effective: EffectiveDesktopConfig,
    pub sources: ConfigSources,
    pub has_gemini_api_key: bool,
}

/// Almacén de secretos (Credential Manager en producción, falso en pruebas).
pub trait SecretStore {
    fn get_gemini_api_key(&self) -> Result<Option<String>, String>;
    fn set_gemini_api_key(&self, secret: &str) -> Result<(), String>;
    fn delete_gemini_api_key(&self) -> Result<(), String>;
}

#[cfg(windows)]
pub struct KeyringSecretStore;

#[cfg(windows)]
impl KeyringSecretStore {
    fn entry() -> Result<keyring::Entry, String> {
        keyring::Entry::new(KEYRING_SERVICE, KEYRING_GEMINI_USER)
            .map_err(|err| format!("No se pudo abrir Windows Credential Manager: {err}"))
    }
}

#[cfg(windows)]
impl SecretStore for KeyringSecretStore {
    fn get_gemini_api_key(&self) -> Result<Option<String>, String> {
        match Self::entry()?.get_password() {
            Ok(value) => Ok(normalize(value)),
            Err(keyring::Error::NoEntry) => Ok(None),
            Err(err) => Err(format!("No se pudo leer la clave de Credential Manager: {err}")),
        }
    }

    fn set_gemini_api_key(&self, secret: &str) -> Result<(), String> {
        Self::entry()?
            .set_password(secret)
            .map_err(|err| format!("No se pudo guardar la clave en Credential Manager: {err}"))
    }

    fn delete_gemini_api_key(&self) -> Result<(), String> {
        match Self::entry()?.delete_credential() {
            Ok(()) | Err(keyring::Error::NoEntry) => Ok(()),
            Err(err) => Err(format!(
                "No se pudo borrar la clave de Credential Manager: {err}"
            )),
        }
    }
}

#[cfg(not(windows))]
pub struct KeyringSecretStore;

#[cfg(not(windows))]
impl SecretStore for KeyringSecretStore {
    fn get_gemini_api_key(&self) -> Result<Option<String>, String> {
        Ok(None)
    }

    fn set_gemini_api_key(&self, _secret: &str) -> Result<(), String> {
        Err("Windows Credential Manager solo está disponible en Windows".to_string())
    }

    fn delete_gemini_api_key(&self) -> Result<(), String> {
        Err("Windows Credential Manager solo está disponible en Windows".to_string())
    }
}

fn normalize(value: String) -> Option<String> {
    let trimmed = value.trim();
    if trimmed.is_empty() {
        None
    } else {
        Some(trimmed.to_string())
    }
}

/// Lectura de variable de entorno recortada y no vacía.
pub fn env_lookup(name: &str) -> Option<String> {
    std::env::var(name).ok().and_then(normalize)
}

/// Resuelve `%LOCALAPPDATA%\LainaStudio\desktop-settings.json` dinámicamente.
pub fn settings_path_with<F>(env: &F) -> Result<PathBuf, String>
where
    F: Fn(&str) -> Option<String>,
{
    let base = env("LOCALAPPDATA")
        .map(PathBuf::from)
        .or_else(|| {
            env("USERPROFILE")
                .map(|home| PathBuf::from(home).join("AppData").join("Local"))
        })
        .ok_or_else(|| "No se pudo resolver LOCALAPPDATA/USERPROFILE para la configuración".to_string())?;
    Ok(base
        .join(SETTINGS_DIR_NAME)
        .join(SETTINGS_FILE_NAME))
}

pub fn default_settings_path() -> Result<PathBuf, String> {
    settings_path_with(&env_lookup)
}

/// Default del motor para `LAINA_DATA_DIR`: `%LOCALAPPDATA%\LainaStudio`.
pub fn default_data_dir_with<F>(env: &F) -> PathBuf
where
    F: Fn(&str) -> Option<String>,
{
    let base = env("LOCALAPPDATA")
        .map(PathBuf::from)
        .or_else(|| {
            env("USERPROFILE")
                .map(|home| PathBuf::from(home).join("AppData").join("Local"))
        })
        .unwrap_or_else(|| PathBuf::from("."));
    base.join(SETTINGS_DIR_NAME)
}

pub fn load_settings_from(path: &Path) -> Result<DesktopSettings, String> {
    match fs::read_to_string(path) {
        Ok(raw) => serde_json::from_str(&raw)
            .map_err(|err| format!("desktop-settings.json inválido: {err}")),
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => Ok(DesktopSettings::default()),
        Err(err) => Err(format!("No se pudo leer desktop-settings.json: {err}")),
    }
}

pub fn save_settings_to(path: &Path, settings: &DesktopSettings) -> Result<(), String> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)
            .map_err(|err| format!("No se pudo crear el directorio de configuración: {err}"))?;
    }
    let body = serde_json::to_string_pretty(settings)
        .map_err(|err| format!("No se pudo serializar desktop-settings.json: {err}"))?;
    fs::write(path, body)
        .map_err(|err| format!("No se pudo escribir desktop-settings.json: {err}"))
}

pub fn load_settings() -> Result<DesktopSettings, String> {
    load_settings_from(&default_settings_path()?)
}

pub fn save_settings(settings: &DesktopSettings) -> Result<(), String> {
    save_settings_to(&default_settings_path()?, settings)
}

fn resolve_value(
    env_value: Option<String>,
    file_value: Option<String>,
) -> (Option<String>, ConfigSource) {
    if let Some(value) = env_value {
        (Some(value), ConfigSource::Env)
    } else if let Some(value) = file_value {
        (Some(value), ConfigSource::File)
    } else {
        (None, ConfigSource::Default)
    }
}

/// Resolución pura de la configuración con precedencia
/// `env > archivo/keyring > default`.
pub fn resolve_config_with<F>(
    settings: &DesktopSettings,
    keyring_secret: Option<String>,
    env: F,
) -> ResolvedConfig
where
    F: Fn(&str) -> Option<String>,
{
    let env_data_dir = env(ENV_DATA_DIR);
    let env_models_dir = env(ENV_MODELS_DIR);
    let env_hf_home = env(ENV_HF_HOME);
    let env_gemini_model = env(ENV_GEMINI_MODEL);
    let env_gemini_timeout = env(ENV_GEMINI_TIMEOUT);
    let env_gemini_api_key = env(ENV_GEMINI_API_KEY);
    let env_engine_port = env(ENV_ENGINE_PORT);

    let file_data_dir = settings.laina_data_dir.as_deref().and_then(|v| normalize(v.to_string()));
    let file_models_dir = settings
        .laina_models_dir
        .as_deref()
        .and_then(|v| normalize(v.to_string()));
    let file_hf_home = settings.hf_home.as_deref().and_then(|v| normalize(v.to_string()));
    let file_gemini_model = settings
        .laina_gemini_model
        .as_deref()
        .and_then(|v| normalize(v.to_string()));
    let file_gemini_timeout = settings
        .laina_gemini_timeout_sec
        .as_deref()
        .and_then(|v| normalize(v.to_string()));

    let (laina_data_dir, data_dir_source) = match resolve_value(env_data_dir, file_data_dir) {
        (Some(value), source) => (value, source),
        (None, _) => (
            default_data_dir_with(&env).to_string_lossy().to_string(),
            ConfigSource::Default,
        ),
    };
    let (laina_models_dir, models_dir_source) = resolve_value(env_models_dir, file_models_dir);
    let (hf_home, hf_home_source) = resolve_value(env_hf_home, file_hf_home);
    let (laina_gemini_model, gemini_model_source) =
        resolve_value(env_gemini_model, file_gemini_model);
    let (laina_gemini_timeout_sec, gemini_timeout_source) =
        resolve_value(env_gemini_timeout, file_gemini_timeout);

    let (gemini_api_key, gemini_key_source) = if let Some(value) = env_gemini_api_key {
        (Some(value), ConfigSource::Env)
    } else if let Some(value) = keyring_secret.and_then(normalize) {
        (Some(value), ConfigSource::CredentialManager)
    } else {
        (None, ConfigSource::Default)
    };

    ResolvedConfig {
        laina_data_dir,
        laina_models_dir,
        hf_home,
        laina_gemini_model,
        laina_gemini_timeout_sec,
        gemini_api_key,
        engine_port: env_engine_port,
        sources: ConfigSources {
            laina_data_dir: data_dir_source,
            laina_models_dir: models_dir_source,
            hf_home: hf_home_source,
            laina_gemini_model: gemini_model_source,
            laina_gemini_timeout_sec: gemini_timeout_source,
            gemini_api_key: gemini_key_source,
        },
    }
}

/// Resolución de runtime: entorno real + `desktop-settings.json` + Credential Manager.
pub fn resolve_runtime_config() -> Result<ResolvedConfig, String> {
    resolve_runtime_config_with(&KeyringSecretStore)
}

fn resolve_runtime_config_with(store: &dyn SecretStore) -> Result<ResolvedConfig, String> {
    let settings = load_settings()?;
    // Si el Credential Manager no está disponible, el motor puede arrancar sin clave.
    let secret = store.get_gemini_api_key().ok().flatten();
    Ok(resolve_config_with(&settings, secret, env_lookup))
}

/// Variables de entorno resueltas que se inyectan al subproceso del motor.
/// Incluye `GEMINI_API_KEY` si procede, pero nunca debe loguearse su contenido.
pub fn engine_env_overrides(resolved: &ResolvedConfig) -> Vec<(String, String)> {
    let mut vars = Vec::new();
    vars.push((
        ENV_DATA_DIR.to_string(),
        resolved.laina_data_dir.clone(),
    ));
    if let Some(value) = &resolved.laina_models_dir {
        vars.push((ENV_MODELS_DIR.to_string(), value.clone()));
    }
    if let Some(value) = &resolved.hf_home {
        vars.push((ENV_HF_HOME.to_string(), value.clone()));
    }
    if let Some(value) = &resolved.laina_gemini_model {
        vars.push((ENV_GEMINI_MODEL.to_string(), value.clone()));
    }
    if let Some(value) = &resolved.laina_gemini_timeout_sec {
        vars.push((ENV_GEMINI_TIMEOUT.to_string(), value.clone()));
    }
    if let Some(value) = &resolved.gemini_api_key {
        vars.push((ENV_GEMINI_API_KEY.to_string(), value.clone()));
    }
    vars
}

/// Construye la vista IPC segura (solo booleano `has_gemini_api_key`).
fn build_view(settings: DesktopSettings, resolved: &ResolvedConfig) -> DesktopConfigView {
    DesktopConfigView {
        overrides: settings,
        effective: EffectiveDesktopConfig {
            laina_data_dir: resolved.laina_data_dir.clone(),
            laina_models_dir: resolved.laina_models_dir.clone(),
            hf_home: resolved.hf_home.clone(),
            laina_gemini_model: resolved.laina_gemini_model.clone(),
            laina_gemini_timeout_sec: resolved.laina_gemini_timeout_sec.clone(),
        },
        sources: resolved.sources.clone(),
        has_gemini_api_key: resolved.gemini_api_key.is_some(),
    }
}

/// Vista de configuración para `get_desktop_config`.
pub fn desktop_config_view() -> Result<DesktopConfigView, String> {
    let settings = load_settings()?;
    let secret = KeyringSecretStore.get_gemini_api_key().ok().flatten();
    let resolved = resolve_config_with(&settings, secret, env_lookup);
    Ok(build_view(settings, &resolved))
}

/// Vista de configuración con almacén inyectable (pruebas).
pub fn desktop_config_view_with<F>(
    path: &Path,
    store: &dyn SecretStore,
    env: F,
) -> Result<DesktopConfigView, String>
where
    F: Fn(&str) -> Option<String>,
{
    let settings = load_settings_from(path)?;
    let secret = store.get_gemini_api_key().ok().flatten();
    let resolved = resolve_config_with(&settings, secret, env);
    Ok(build_view(settings, &resolved))
}

fn normalize_path_override(raw: String) -> Result<Option<String>, String> {
    if raw.contains('\0') {
        return Err("La ruta contiene caracteres nulos no permitidos".to_string());
    }
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        Ok(None)
    } else {
        Ok(Some(trimmed.to_string()))
    }
}

/// Valida el timeout de Gemini como número estrictamente mayor que 0.
/// Devuelve `None` cuando se quiere eliminar el override (cadena vacía).
fn normalize_timeout_override(raw: String) -> Result<Option<String>, String> {
    if raw.contains('\0') {
        return Err("El timeout contiene caracteres no permitidos".to_string());
    }
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Ok(None);
    }
    match trimmed.parse::<f64>() {
        Ok(value) if value.is_finite() && value > 0.0 => Ok(Some(trimmed.to_string())),
        _ => Err(format!(
            "{ENV_GEMINI_TIMEOUT} debe ser un número mayor que 0."
        )),
    }
}

/// Aplica `DesktopConfigInput` sobre `path` y `store`.
/// Nunca persiste `GEMINI_API_KEY` en el archivo de configuración.
pub fn apply_desktop_config_to(
    input: DesktopConfigInput,
    path: &Path,
    store: &dyn SecretStore,
) -> Result<(), String> {
    let mut settings = load_settings_from(path)?;

    if let Some(raw) = input.laina_data_dir {
        settings.laina_data_dir = normalize_path_override(raw)?;
    }
    if let Some(raw) = input.laina_models_dir {
        settings.laina_models_dir = normalize_path_override(raw)?;
    }
    if let Some(raw) = input.hf_home {
        settings.hf_home = normalize_path_override(raw)?;
    }
    if let Some(raw) = input.laina_gemini_model {
        if raw.contains('\0') {
            return Err("El modelo contiene caracteres no permitidos".to_string());
        }
        settings.laina_gemini_model = normalize(raw);
    }
    if let Some(raw) = input.laina_gemini_timeout_sec {
        settings.laina_gemini_timeout_sec = normalize_timeout_override(raw)?;
    }

    save_settings_to(path, &settings)?;

    if input.clear_gemini_api_key == Some(true) {
        store.delete_gemini_api_key()?;
    } else if let Some(raw) = input.gemini_api_key {
        match normalize(raw) {
            Some(secret) => store.set_gemini_api_key(&secret)?,
            None => store.delete_gemini_api_key()?,
        }
    }
    Ok(())
}

/// Persiste configuración de escritorio (rutas + Credential Manager opcional).
pub fn apply_desktop_config(input: DesktopConfigInput) -> Result<(), String> {
    apply_desktop_config_to(input, &default_settings_path()?, &KeyringSecretStore)
}

/// `LAINA_DATA_DIR` efectivo (env > archivo > default del motor).
pub fn effective_data_dir() -> Result<PathBuf, String> {
    let settings = load_settings()?;
    let resolved = resolve_config_with(&settings, None, env_lookup);
    Ok(PathBuf::from(resolved.laina_data_dir))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Mutex;

    #[derive(Default)]
    struct FakeSecretStore {
        secret: Mutex<Option<String>>,
    }

    impl SecretStore for FakeSecretStore {
        fn get_gemini_api_key(&self) -> Result<Option<String>, String> {
            Ok(self.secret.lock().unwrap().clone())
        }

        fn set_gemini_api_key(&self, secret: &str) -> Result<(), String> {
            *self.secret.lock().unwrap() = Some(secret.to_string());
            Ok(())
        }

        fn delete_gemini_api_key(&self) -> Result<(), String> {
            *self.secret.lock().unwrap() = None;
            Ok(())
        }
    }

    fn temp_file(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "laina-config-test-{}-{}",
            std::process::id(),
            name
        ));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir.join(SETTINGS_FILE_NAME)
    }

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

    fn env_value(pairs: &[(String, String)], key: &str) -> Option<String> {
        pairs.iter().find(|(k, _)| k == key).map(|(_, v)| v.clone())
    }

    #[test]
    fn precedence_env_over_file_and_keyring_over_defaults() {
        let settings = DesktopSettings {
            laina_data_dir: Some("C:\\file-data".to_string()),
            laina_models_dir: Some("C:\\file-models".to_string()),
            hf_home: Some("C:\\file-hf".to_string()),
            laina_gemini_model: Some("file-model".to_string()),
            ..Default::default()
        };

        // 1) env explícito gana sobre archivo para LAINA_DATA_DIR.
        // 2) archivo gana sobre default para el resto.
        // 3) Credential Manager se usa cuando no hay env de GEMINI_API_KEY.
        let resolved = resolve_config_with(
            &settings,
            Some("keyring-secret".to_string()),
            map_env(&[("LAINA_DATA_DIR", "C:\\env-data")]),
        );
        assert_eq!(resolved.laina_data_dir, "C:\\env-data");
        assert_eq!(resolved.sources.laina_data_dir, ConfigSource::Env);
        assert_eq!(resolved.laina_models_dir.as_deref(), Some("C:\\file-models"));
        assert_eq!(resolved.sources.laina_models_dir, ConfigSource::File);
        assert_eq!(resolved.hf_home.as_deref(), Some("C:\\file-hf"));
        assert_eq!(resolved.sources.hf_home, ConfigSource::File);
        assert_eq!(resolved.laina_gemini_model.as_deref(), Some("file-model"));
        assert_eq!(resolved.sources.laina_gemini_model, ConfigSource::File);
        assert_eq!(resolved.gemini_api_key.as_deref(), Some("keyring-secret"));
        assert_eq!(
            resolved.sources.gemini_api_key,
            ConfigSource::CredentialManager
        );

        // GEMINI_API_KEY explícita del entorno gana sobre Credential Manager.
        let resolved_env_key = resolve_config_with(
            &settings,
            Some("keyring-secret".to_string()),
            map_env(&[("GEMINI_API_KEY", "env-secret")]),
        );
        assert_eq!(
            resolved_env_key.gemini_api_key.as_deref(),
            Some("env-secret")
        );
        assert_eq!(resolved_env_key.sources.gemini_api_key, ConfigSource::Env);
    }

    #[test]
    fn precedence_without_overrides_falls_back_to_engine_defaults() {
        let settings = DesktopSettings::default();
        let resolved = resolve_config_with(
            &settings,
            None,
            map_env(&[
                ("LOCALAPPDATA", "C:\\Users\\Tester\\AppData\\Local"),
            ]),
        );
        assert_eq!(
            resolved.laina_data_dir,
            "C:\\Users\\Tester\\AppData\\Local\\LainaStudio"
        );
        assert_eq!(resolved.sources.laina_data_dir, ConfigSource::Default);
        assert!(resolved.laina_models_dir.is_none());
        assert_eq!(resolved.sources.laina_models_dir, ConfigSource::Default);
        assert!(resolved.hf_home.is_none());
        assert_eq!(resolved.sources.hf_home, ConfigSource::Default);
        assert!(resolved.laina_gemini_model.is_none());
        assert_eq!(resolved.sources.laina_gemini_model, ConfigSource::Default);
        assert!(resolved.gemini_api_key.is_none());
        assert_eq!(resolved.sources.gemini_api_key, ConfigSource::Default);
    }

    #[test]
    fn env_overrides_file_for_every_path_setting() {
        let settings = DesktopSettings {
            laina_data_dir: Some("C:\\file-data".to_string()),
            laina_models_dir: Some("C:\\file-models".to_string()),
            hf_home: Some("C:\\file-hf".to_string()),
            laina_gemini_model: Some("file-model".to_string()),
            ..Default::default()
        };
        let resolved = resolve_config_with(
            &settings,
            None,
            map_env(&[
                ("LAINA_DATA_DIR", "C:\\env-data"),
                ("LAINA_MODELS_DIR", "C:\\env-models"),
                ("HF_HOME", "C:\\env-hf"),
                ("LAINA_GEMINI_MODEL", "env-model"),
                ("LAINA_ENGINE_PORT", "9001"),
            ]),
        );
        assert_eq!(resolved.laina_data_dir, "C:\\env-data");
        assert_eq!(resolved.laina_models_dir.as_deref(), Some("C:\\env-models"));
        assert_eq!(resolved.hf_home.as_deref(), Some("C:\\env-hf"));
        assert_eq!(resolved.laina_gemini_model.as_deref(), Some("env-model"));
        assert_eq!(resolved.engine_port.as_deref(), Some("9001"));
        assert_eq!(resolved.sources.laina_data_dir, ConfigSource::Env);
        assert_eq!(resolved.sources.laina_models_dir, ConfigSource::Env);
        assert_eq!(resolved.sources.hf_home, ConfigSource::Env);
        assert_eq!(resolved.sources.laina_gemini_model, ConfigSource::Env);
    }

    #[test]
    fn settings_roundtrip_never_stores_secret() {
        let path = temp_file("roundtrip");
        let input = DesktopConfigInput {
            laina_data_dir: Some("D:\\LainaData".to_string()),
            laina_models_dir: Some("".to_string()),
            hf_home: Some("D:\\hf".to_string()),
            laina_gemini_model: Some("gemini-x".to_string()),
            laina_gemini_timeout_sec: Some("75".to_string()),
            gemini_api_key: Some("super-secret-key".to_string()),
            clear_gemini_api_key: None,
        };
        let store = FakeSecretStore::default();
        apply_desktop_config_to(input, &path, &store).unwrap();

        let raw = fs::read_to_string(&path).unwrap();
        assert!(!raw.contains("super-secret-key"));
        assert!(!raw.contains("GEMINI_API_KEY"));

        let loaded = load_settings_from(&path).unwrap();
        assert_eq!(loaded.laina_data_dir.as_deref(), Some("D:\\LainaData"));
        assert!(loaded.laina_models_dir.is_none());
        assert_eq!(loaded.hf_home.as_deref(), Some("D:\\hf"));
        assert_eq!(loaded.laina_gemini_model.as_deref(), Some("gemini-x"));
        assert_eq!(loaded.laina_gemini_timeout_sec.as_deref(), Some("75"));
        assert_eq!(
            store.get_gemini_api_key().unwrap().as_deref(),
            Some("super-secret-key")
        );

        // La vista IPC solo expone el booleano, nunca el secreto.
        let view = desktop_config_view_with(
            &path,
            &store,
            map_env(&[("LOCALAPPDATA", "C:\\Users\\Tester\\AppData\\Local")]),
        )
        .unwrap();
        assert!(view.has_gemini_api_key);
        let serialized = serde_json::to_string(&view).unwrap();
        assert!(!serialized.contains("super-secret-key"));
        assert!(serialized.contains("\"has_gemini_api_key\":true"));

        // Borrar la clave con cadena vacía o clear=true.
        let clear = DesktopConfigInput {
            gemini_api_key: Some("".to_string()),
            ..Default::default()
        };
        apply_desktop_config_to(clear, &path, &store).unwrap();
        assert!(store.get_gemini_api_key().unwrap().is_none());
    }

    #[test]
    fn settings_path_is_dynamic_from_local_app_data() {
        let path = settings_path_with(&map_env(&[(
            "LOCALAPPDATA",
            "C:\\Custom\\LocalAppData",
        )]))
        .unwrap();
        assert_eq!(
            path,
            PathBuf::from("C:\\Custom\\LocalAppData")
                .join("LainaStudio")
                .join("desktop-settings.json")
        );
    }

    #[test]
    fn timeout_override_is_validated_positive_and_removable() {
        assert_eq!(
            normalize_timeout_override("90".to_string()).unwrap(),
            Some("90".to_string())
        );
        assert_eq!(
            normalize_timeout_override(" 12.5 ".to_string()).unwrap(),
            Some("12.5".to_string())
        );
        assert_eq!(normalize_timeout_override("".to_string()).unwrap(), None);
        assert!(normalize_timeout_override("0".to_string()).is_err());
        assert!(normalize_timeout_override("-1".to_string()).is_err());
        assert!(normalize_timeout_override("abc".to_string()).is_err());
        assert!(normalize_timeout_override("nan".to_string()).is_err());
    }

    #[test]
    fn timeout_resolves_env_over_file_and_injects_to_engine() {
        let settings = DesktopSettings {
            laina_gemini_timeout_sec: Some("30".to_string()),
            ..Default::default()
        };
        let resolved = resolve_config_with(
            &settings,
            None,
            map_env(&[("LAINA_GEMINI_TIMEOUT_SEC", "45")]),
        );
        assert_eq!(resolved.laina_gemini_timeout_sec.as_deref(), Some("45"));
        assert_eq!(
            resolved.sources.laina_gemini_timeout_sec,
            ConfigSource::Env
        );

        let vars = engine_env_overrides(&resolved);
        assert_eq!(
            env_value(&vars, ENV_GEMINI_TIMEOUT),
            Some("45".to_string())
        );

        // Sin env, el archivo prevalece.
        let file_only = resolve_config_with(&settings, None, map_env(&[]));
        assert_eq!(file_only.laina_gemini_timeout_sec.as_deref(), Some("30"));
        assert_eq!(
            file_only.sources.laina_gemini_timeout_sec,
            ConfigSource::File
        );
    }
}
