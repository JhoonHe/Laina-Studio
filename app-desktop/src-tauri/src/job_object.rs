//! Wrapper RAII sobre un Windows Job Object con `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`.
//!
//! Cuando el último handle del Job Object se cierra (cierre normal, crash o
//! terminación desde el Administrador de Tareas), Windows termina todos los
//! procesos asignados, incluidos los subprocesos que estos hayan creado
//! (`whisper_worker`, Node/Remotion, etc.).

#[cfg(windows)]
mod platform {
    use std::io;
    use std::mem::size_of;
    use std::os::windows::io::AsRawHandle;
    use std::process::Child;

    use windows_sys::Win32::Foundation::{CloseHandle, HANDLE};
    use windows_sys::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
        SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    };

    /// Job Object RAII. Al hacer `Drop` se cierra el handle y, con
    /// `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, Windows termina los procesos asignados.
    pub struct WindowsJobObject {
        handle: HANDLE,
    }

    // Un HANDLE de Job Object puede cerrarse o usarse desde cualquier hilo.
    unsafe impl Send for WindowsJobObject {}
    unsafe impl Sync for WindowsJobObject {}

    impl WindowsJobObject {
        /// Crea el Job Object y activa `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`.
        pub fn new() -> io::Result<Self> {
            // SAFETY: punteros nulos son válidos para atributos y nombre opcionales.
            let handle = unsafe { CreateJobObjectW(std::ptr::null(), std::ptr::null()) };
            if handle.is_null() {
                return Err(io::Error::last_os_error());
            }

            let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION =
                // SAFETY: estructura POD de Win32; zeroed es un estado inicial válido.
                unsafe { std::mem::zeroed() };
            info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;

            // SAFETY: `info` es válido y su tamaño coincide con la clase solicitada.
            let ok = unsafe {
                SetInformationJobObject(
                    handle,
                    JobObjectExtendedLimitInformation,
                    &info as *const _ as *const std::ffi::c_void,
                    size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
                )
            };
            if ok == 0 {
                let err = io::Error::last_os_error();
                // SAFETY: el handle acababa de crearse y aún no se ha transferido.
                unsafe {
                    CloseHandle(handle);
                }
                return Err(err);
            }

            Ok(Self { handle })
        }

        /// Asigna un proceso hijo al Job Object (debe llamarse justo tras el spawn).
        pub fn assign_process(&self, child: &Child) -> io::Result<()> {
            let process_handle = child.as_raw_handle() as HANDLE;
            // SAFETY: ambos handles son válidos mientras viven `self` y `child`.
            let ok = unsafe { AssignProcessToJobObject(self.handle, process_handle) };
            if ok == 0 {
                return Err(io::Error::last_os_error());
            }
            Ok(())
        }
    }

    impl Drop for WindowsJobObject {
        fn drop(&mut self) {
            if !self.handle.is_null() {
                // SAFETY: el handle es propiedad exclusiva de esta instancia.
                unsafe {
                    CloseHandle(self.handle);
                }
                self.handle = std::ptr::null_mut();
            }
        }
    }
}

#[cfg(not(windows))]
mod platform {
    use std::io;
    use std::process::Child;

    /// Stub no-op para plataformas no Windows.
    pub struct WindowsJobObject;

    impl WindowsJobObject {
        pub fn new() -> io::Result<Self> {
            Ok(Self)
        }

        pub fn assign_process(&self, _child: &Child) -> io::Result<()> {
            Ok(())
        }
    }
}

pub use platform::WindowsJobObject;

#[cfg(all(test, windows))]
mod tests {
    use super::WindowsJobObject;
    use std::process::{Command, Stdio};
    use std::thread;
    use std::time::{Duration, Instant};

    #[test]
    fn closing_job_object_terminates_assigned_child() {
        // `ping` sin `-w` mantiene el proceso vivo ~30 s si no se le mata.
        let mut child = Command::new("ping")
            .args(["-n", "30", "127.0.0.1"])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
            .expect("spawn ping");

        let job = WindowsJobObject::new().expect("crear Job Object");
        job.assign_process(&child).expect("asignar proceso al Job Object");

        thread::sleep(Duration::from_millis(150));
        assert!(
            child.try_wait().expect("try_wait inicial").is_none(),
            "el proceso hijo debe seguir vivo antes de cerrar el Job Object"
        );

        drop(job);

        let deadline = Instant::now() + Duration::from_secs(5);
        let mut exited = false;
        while Instant::now() < deadline {
            if child.try_wait().expect("try_wait tras cerrar job").is_some() {
                exited = true;
                break;
            }
            thread::sleep(Duration::from_millis(50));
        }
        if !exited {
            let _ = child.kill();
            let _ = child.wait();
            panic!("el proceso hijo no terminó al liberar el WindowsJobObject");
        }
    }
}
