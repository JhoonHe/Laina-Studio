//! Comandos IPC de Tauri limitados estrictamente a integración con el SO y
//! supervisión del motor (Regla 6 de `AGENTS.md`: sin SQLite ni lógica de dominio).

use std::path::{Component, Path, PathBuf};
use std::sync::Arc;

use crate::config_store::{
    self, DesktopConfigInput, DesktopConfigView,
};
use crate::engine_manager::{EngineConnection, EngineManager};
use crate::AppState;

/// Devuelve el estado actual de conexión al motor local.
#[tauri::command]
pub fn get_engine_connection(state: tauri::State<'_, AppState>) -> EngineConnection {
    state.engine.connection()
}

/// Reinicia el motor aplicando la configuración vigente.
#[tauri::command]
pub async fn restart_engine(
    state: tauri::State<'_, AppState>,
) -> Result<EngineConnection, String> {
    let engine: Arc<EngineManager> = Arc::clone(&state.engine);
    tauri::async_runtime::spawn_blocking(move || engine.restart())
        .await
        .map_err(|err| format!("Fallo interno al reiniciar el motor: {err}"))?
}

/// Valida que `project_id` sea un único componente de nombre seguro.
pub fn validate_project_id(project_id: &str) -> Result<(), String> {
    if project_id.is_empty() {
        return Err("project_id vacío".to_string());
    }
    if project_id.trim() != project_id || project_id.ends_with('.') {
        return Err("project_id contiene espacios o puntos no permitidos".to_string());
    }
    if project_id == "." || project_id == ".." {
        return Err("project_id no puede ser '.' ni '..'".to_string());
    }
    if project_id.chars().any(|c| {
        c.is_control()
            || matches!(c, '/' | '\\' | ':' | '*' | '?' | '"' | '<' | '>' | '|' | '\0')
    }) {
        return Err("project_id contiene caracteres no permitidos".to_string());
    }
    let mut components = Path::new(project_id).components();
    match (components.next(), components.next()) {
        (Some(Component::Normal(_)), None) => Ok(()),
        _ => Err("project_id no es un componente de ruta válido".to_string()),
    }
}

/// Valida `relative_path` dentro de `output/` y devuelve sus segmentos normalizados.
/// Rechaza rutas absolutas, unidades, `..`, `.`, segmentos vacíos y `:` (ADS).
pub fn validate_relative_output_path(relative_path: &str) -> Result<Vec<String>, String> {
    if relative_path.is_empty() {
        return Err("La ruta relativa está vacía".to_string());
    }
    if relative_path.chars().any(|c| c.is_control() || c == '\0') {
        return Err("La ruta relativa contiene caracteres de control".to_string());
    }
    if relative_path.starts_with('/') || relative_path.starts_with('\\') {
        return Err("La ruta relativa no puede ser absoluta".to_string());
    }
    let raw_path = Path::new(relative_path);
    if raw_path.is_absolute()
        || raw_path
            .components()
            .any(|component| matches!(component, Component::Prefix(_) | Component::RootDir))
    {
        return Err("La ruta relativa no puede ser absoluta ni incluir unidad".to_string());
    }

    let mut segments = Vec::new();
    for segment in relative_path.split(|c| c == '/' || c == '\\') {
        if segment.is_empty() {
            return Err("La ruta relativa contiene separadores vacíos".to_string());
        }
        if segment == "." || segment == ".." {
            return Err("La ruta relativa no puede contener '.' ni '..'".to_string());
        }
        if segment.chars().any(|c| {
            c.is_control()
                || matches!(c, ':' | '*' | '?' | '"' | '<' | '>' | '|' | '\0')
        }) {
            return Err("La ruta relativa contiene caracteres no permitidos".to_string());
        }
        if segment.ends_with('.') {
            return Err("La ruta relativa contiene segmentos con punto final".to_string());
        }
        segments.push(segment.to_string());
    }
    if segments.is_empty() {
        return Err("La ruta relativa está vacía".to_string());
    }
    Ok(segments)
}

/// Resuelve y verifica contención estricta de un archivo dentro de
/// `<data_dir>/projects/<project_id>/output/`, siguiendo symlinks con `canonicalize`.
pub fn resolve_output_file(
    data_dir: &Path,
    project_id: &str,
    relative_path: &str,
) -> Result<PathBuf, String> {
    validate_project_id(project_id)?;
    let segments = validate_relative_output_path(relative_path)?;

    let output_root = data_dir
        .join("projects")
        .join(project_id)
        .join("output");
    let canonical_root = std::fs::canonicalize(&output_root)
        .map_err(|_| "No existe el directorio de salida del proyecto".to_string())?;

    let mut candidate = output_root.clone();
    for segment in &segments {
        candidate.push(segment);
    }
    let canonical_candidate = std::fs::canonicalize(&candidate)
        .map_err(|_| "El archivo de salida no existe".to_string())?;

    if !canonical_candidate.starts_with(&canonical_root)
        || canonical_candidate == canonical_root
    {
        return Err("La ruta escapa del directorio de salida del proyecto".to_string());
    }
    let metadata = std::fs::metadata(&canonical_candidate)
        .map_err(|_| "El archivo de salida no existe".to_string())?;
    if !metadata.is_file() {
        return Err("La ruta indicada no corresponde a un archivo de salida".to_string());
    }
    Ok(canonical_candidate)
}

#[cfg(windows)]
fn reveal_in_explorer(path: &Path) -> Result<(), String> {
    use std::os::windows::process::CommandExt;
    use std::process::Command;

    if path.to_string_lossy().contains('"') {
        return Err("La ruta contiene comillas no permitidas".to_string());
    }
    Command::new("explorer.exe")
        .raw_arg(format!("/select,\"{}\"", path.display()))
        .spawn()
        .map(|_| ())
        .map_err(|err| format!("No se pudo abrir el Explorador de Windows: {err}"))
}

#[cfg(not(windows))]
fn reveal_in_explorer(_path: &Path) -> Result<(), String> {
    Err("Abrir el Explorador solo está soportado en Windows".to_string())
}

/// Revela en el Explorador de Windows un archivo dentro del `output/` del proyecto.
#[tauri::command]
pub fn reveal_project_output(project_id: String, relative_path: String) -> Result<(), String> {
    let data_dir = config_store::effective_data_dir()?;
    let path = resolve_output_file(&data_dir, &project_id, &relative_path)?;
    reveal_in_explorer(&path)
}

/// Devuelve la configuración de escritorio sin exponer jamás `GEMINI_API_KEY`.
#[tauri::command]
pub fn get_desktop_config() -> Result<DesktopConfigView, String> {
    config_store::desktop_config_view()
}

/// Guarda overrides de rutas y, opcionalmente, actualiza/borra `GEMINI_API_KEY`.
#[tauri::command]
pub fn save_desktop_config(input: DesktopConfigInput) -> Result<(), String> {
    config_store::apply_desktop_config(input)
}

/// Abre el diálogo nativo de selección de carpeta y devuelve la ruta elegida
/// (o `None` si el usuario cancela). Se ejecuta en un hilo de bloqueo para no
/// congelar la UI.
#[tauri::command]
pub async fn select_directory() -> Result<Option<String>, String> {
    tauri::async_runtime::spawn_blocking(|| {
        rfd::FileDialog::new()
            .set_title("Seleccionar carpeta")
            .pick_folder()
            .map(|path| path.to_string_lossy().to_string())
    })
    .await
    .map_err(|err| format!("Fallo interno al abrir el selector de carpetas: {err}"))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    fn temp_root(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "laina-commands-test-{}-{}",
            std::process::id(),
            name
        ));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn reveal_rejects_path_traversal_and_escapes() {
        let invalid_paths = [
            "",
            ".",
            "..",
            "../secret.mp4",
            "..\\secret.mp4",
            "sub/../../secret.mp4",
            "sub\\..\\..\\secret.mp4",
            "a/./b.mp4",
            "a//b.mp4",
            "a/",
            "/etc/passwd",
            "\\Windows\\System32\\cmd.exe",
            "C:\\Windows\\System32\\cmd.exe",
            "C:secret.mp4",
            "output:ads.mp4",
            "video.mp4:stream",
            "sub/\0video.mp4",
        ];
        for path in invalid_paths {
            assert!(
                validate_relative_output_path(path).is_err(),
                "debía rechazar la ruta relativa {path:?}"
            );
        }
    }

    #[test]
    fn reveal_rejects_invalid_project_ids() {
        for project_id in ["", ".", "..", "../other", "a/b", "a\\b", "C:id", "id\0"] {
            assert!(
                validate_project_id(project_id).is_err(),
                "debía rechazar project_id {project_id:?}"
            );
        }
        assert!(validate_project_id("proj-123_abc").is_ok());
    }

    #[test]
    fn reveal_accepts_only_files_contained_in_project_output() {
        let root = temp_root("containment");
        let data_dir = root.join("data");
        let output_dir = data_dir.join("projects").join("proj-1").join("output");
        let nested_dir = output_dir.join("sub");
        fs::create_dir_all(&nested_dir).unwrap();
        let video = output_dir.join("video.mp4");
        let nested = nested_dir.join("extra.mp4");
        let outside = data_dir.join("projects").join("proj-1").join("secret.mp4");
        fs::write(&video, b"mp4").unwrap();
        fs::write(&nested, b"mp4").unwrap();
        fs::write(&outside, b"secret").unwrap();

        let resolved = resolve_output_file(&data_dir, "proj-1", "video.mp4").unwrap();
        assert_eq!(
            resolved,
            fs::canonicalize(&video).unwrap(),
            "debe devolver la ruta canónica del archivo dentro de output/"
        );
        let resolved_nested =
            resolve_output_file(&data_dir, "proj-1", "sub\\extra.mp4").unwrap();
        assert_eq!(resolved_nested, fs::canonicalize(&nested).unwrap());

        // Escapes y traversal se rechazan aunque el archivo exista fuera.
        assert!(resolve_output_file(&data_dir, "proj-1", "../secret.mp4").is_err());
        assert!(resolve_output_file(&data_dir, "proj-1", "..\\secret.mp4").is_err());
        assert!(resolve_output_file(&data_dir, "..", "video.mp4").is_err());
        // Archivo inexistente dentro de output/ también se rechaza.
        assert!(resolve_output_file(&data_dir, "proj-1", "missing.mp4").is_err());
        // Un directorio no es un archivo de salida válido.
        assert!(resolve_output_file(&data_dir, "proj-1", "sub").is_err());

        let _ = fs::remove_dir_all(&root);
    }
}
