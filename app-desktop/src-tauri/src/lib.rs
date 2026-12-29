pub mod commands;
pub mod config_store;
pub mod engine_manager;
pub mod job_object;

use std::sync::Arc;

use tauri::{Manager, RunEvent};

use engine_manager::EngineManager;

/// Estado compartido del host: únicamente el gestor del motor.
pub struct AppState {
    pub engine: Arc<EngineManager>,
}

pub fn run() {
    let engine = Arc::new(EngineManager::new());
    let engine_for_setup = Arc::clone(&engine);

    let app = tauri::Builder::default()
        .manage(AppState { engine })
        .invoke_handler(tauri::generate_handler![
            commands::get_engine_connection,
            commands::restart_engine,
            commands::reveal_project_output,
            commands::get_desktop_config,
            commands::save_desktop_config,
            commands::select_directory,
        ])
        .setup(move |app| {
            match app.path().resource_dir() {
                Ok(resource_dir) => {
                    let resource_dir = engine_manager::normalize_resource_dir(&resource_dir);
                    engine_for_setup.set_resource_dir(resource_dir);
                }
                Err(err) => {
                    eprintln!("[engine] no se pudo resolver resource_dir(): {err}");
                }
            }
            engine_for_setup.start_in_background();
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error al construir la aplicación Tauri de Laina Studio");

    app.run(|app_handle, event| match event {
        RunEvent::ExitRequested { .. } | RunEvent::Exit => {
            if let Some(state) = app_handle.try_state::<AppState>() {
                state.engine.shutdown();
            }
        }
        _ => {}
    });
}
