<!-- Ver con vista previa usando Ctrl + Shift + V -->
# Plataforma de Catálogo y Reseñas

Aplicación web desarrollada en **Python + Flask** con base de datos **SQLite** para la visualización de ítems (videojuegos, películas y locales) y gestión de reseñas.

---

## 1. Requisitos previos y herramientas recomendadas

* **Python 3.10 o superior** instalado en el sistema.
* **Git** instalado (para clonar el repositorio y subir cambios).
  * En Windows, puedes instalarlo desde PowerShell con `winget install --id Git.Git -e --source winget` o descargar el instalador oficial desde [git-scm.com/download/win](https://git-scm.com/download/win).
  * Después de instalarlo, abre una terminal nueva y verifica con `git --version`.
* **Visual Studio Code** con las siguientes extensiones recomendadas:
  * *Python* (Microsoft)
  * *SQLite Viewer* (Florian Klampfer) — permite abrir `catalogo.db` visualmente como una tabla para revisar registros sin escribir consultas.

---

## 2. Instalación y puesta en marcha (Paso a paso)

Sigue estos comandos en la terminal de VS Code (`Ctrl + ñ`) la primera vez que descargues el proyecto:

1. **Clonar el repositorio (solo la primera vez):**
   ```cmd
   git clone https://github.com/fabiomartinez494/plataforma-catalogo-resenas.git
   cd plataforma-catalogo-resenas
   ```

2. **Crear el entorno virtual:**
   ```cmd
   python -m venv .venv
   ```

3. **Activar el entorno virtual (Windows):**
   * En CMD:
     ```cmd
     .venv\Scripts\activate
     ```
   * En PowerShell (si da error de permisos, ejecutar primero `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`):
     ```powershell
     .venv\Scripts\Activate.ps1
     ```
   *(Verifica que aparezca `(.venv)` en verde al principio de la línea).*

4. **Instalar las dependencias del proyecto:**
   ```cmd
   pip install -r requirements.txt
   ```

5. **Crear la base de datos SQLite y cargar datos demo de desarrollo:**
   ```cmd
   python database.py
   ```
   *(La inicialización es aditiva: crea las tablas que falten y agrega los datos demo
   solo si la base está vacía. No borra reseñas, ítems ni favoritos existentes.)*

6. **Levantar el servidor local:**
   ```cmd
   python app.py
   ```
   Abre tu navegador en: `[http://127.0.0.1:5000/catalogo](http://127.0.0.1:5000/catalogo)`

### Ejecución en producción

* No publiques el servidor de desarrollo de `python app.py`: ejecuta `run_production.py` con Waitress.
* Configura `APP_ENV=production`, `SECRET_KEY` (aleatoria, de al menos 32 caracteres), `PUBLIC_BASE_URL` (URL HTTPS pública) y SMTP: `SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM`, `SMTP_USERNAME`, `SMTP_PASSWORD` y `SMTP_SECURITY` (`starttls` o `ssl`). Las variables pueden gestionarse desde el hosting o un `.env` local no versionado. Genera una clave con `python -c "import secrets; print(secrets.token_urlsafe(48))"` y conserva el mismo valor entre reinicios.
* Configura `DATABASE_PATH` hacia un disco persistente y con respaldo. SQLite debe residir en almacenamiento persistente y compartido por una sola instancia de la app; no uses varios servidores concurrentes contra el mismo archivo.
* Crea la cuenta administradora con `python create_admin.py correo@tudominio.cl` en un entorno con `APP_ENV=production`, base de datos persistente y `.env`/variables configuradas. El comando pide la contraseña sin mostrarla. Las cuentas demo conocidas se desactivan en la primera inicialización de producción.
* En producción, el servidor exige configuración de correo y clave segura, desactiva las rutas de simulación, habilita CSRF y cookies seguras y mantiene `debug` apagado. El inicio de sesión, registro, reenvío de verificación y recuperación tienen límites de frecuencia por IP. `RATELIMIT_STORAGE_URI=memory://` es suficiente para una instancia; al escalar, configura un almacenamiento compartido como Redis. Si el hosting coloca un proxy inverso de confianza delante de Waitress, define `TRUSTED_PROXY_COUNT` con el número exacto de proxies que sobrescriben `X-Forwarded-For` y `X-Forwarded-Proto`; no lo habilites para proxies no confiables.
* El registro necesita verificación por correo. Los enlaces son de un solo uso y expiran (24 h para verificación, 1 h para recuperación). Antes de publicar, prueba el envío y recepción real con el SMTP que usarás. Los datos externos de videojuegos y películas también requieren sus credenciales en `.env`.
* Ejecuta `python backup_catalog.py --output-dir "D:\respaldos\catalogo"` para crear un ZIP con una copia consistente de SQLite y los avatares. El archivo no está cifrado: guárdalo en almacenamiento privado, con acceso restringido y cifrado en reposo. El comando no configura una política automática de frecuencia ni retención.
* Para restaurar, detén la aplicación, extrae `catalogo.sqlite3` del ZIP y configúralo como `DATABASE_PATH`; restaura también los archivos de `static/uploads/avatars/`. Comprueba la integridad y permisos antes de volver a iniciar el servidor. No reemplaces una base que esté abierta por la aplicación.

---

## 3. Estructura del proyecto

```text
plataforma-catalogo-resenas/
├── .venv/               # Entorno virtual (ignorado en Git)
├── static/
│   └── img/             # Imágenes locales del catálogo (.jpg / .png)
├── templates/
│   ├── catalogo.html    # Vista principal del catálogo (HU-03)
│   └── detalle.html     # Vista de detalle, formulario y reseñas (HU-04 / HU-05)
├── app.py               # Rutas de Flask y lógica del servidor
├── database.py          # Conexión a SQLite e inicialización de tablas
├── schema.sql           # Esquema de tablas, aditivo
├── seed_dev.sql         # Cuentas y registros de prueba solo para desarrollo
├── catalogo.db          # Archivo de base de datos local (generado por database.py)
├── create_admin.py      # Alta interactiva del primer administrador
├── run_production.py    # Servidor WSGI Waitress
├── requirements.txt     # Librerías necesarias (Flask, python-dotenv, etc.)
└── .gitignore           # Archivos excluidos del repositorio
```

---

## 4. Flujo de trabajo con Git (Para el equipo)

Antes de empezar a editar código cada día, descarga los cambios de tus compañeros. Cuando termines tu parte, guarda y sube tus avances:

```cmd
git pull
git add .
git commit -m "Descripción clara de los cambios realizados"
git push
```

---

## 5. Reglas importantes antes de modificar el código

* **No subir `catalogo.db` ni `.venv/` a GitHub:** Ya están bloqueados en `.gitignore`. Cada integrante genera su propia base de datos local ejecutando `python database.py`.
* **Cómo modificar tablas o datos de prueba:** `python database.py` no reinicia ni borra la base; aplica el esquema aditivo y carga `seed_dev.sql` solo en una base vacía fuera de producción. No ejecutes manualmente el archivo de semillas en producción. Haz un respaldo antes de cambiar el esquema.
* **Extensión de imágenes:** Al agregar fotos en `static/img/`, verifica en el explorador de VS Code que no tengan doble extensión (como `.jpg.jpg`) y que el nombre coincida exacto (mayúsculas/minúsculas) con la ruta en `schema.sql`.
* **HU-01 y HU-02 (registro e inicio de sesión):**
  * El registro está disponible en `/registro`; las contraseñas nuevas se guardan como hash.
  * El inicio y cierre de sesión están disponibles en `/login` y `/logout`. El rol se conserva en `session["rol"]` para las funciones de administrador.
  * Las cuentas demo y la contraseña `123456` existen solo en desarrollo. En producción no se insertan y las cuentas demo preexistentes se desactivan.
  * Las rutas `/simular-login`, `/simular-admin` y `/simular-logout` se conservan solo para demos locales. No las expongas en una instalación pública.
  * Las contraseñas nuevas requieren entre 12 y 128 caracteres y se almacenan con hash. Las cuentas antiguas conservan los hashes existentes; las cuentas antiguas sin contraseña deben usar recuperación cuando tengan correo verificado.
  * Los cambios de contraseña y recuperación invalidan los enlaces pendientes. La eliminación de cuenta borra favoritos, credenciales y avatar, y anonimiza las reseñas conservando su texto y calificación.
  * Define `SECRET_KEY` como variable de entorno fuera del entorno local.
  * El menú de cuenta permite subir una foto JPG, PNG o WebP de hasta 2 MB; se convierte y guarda localmente como WebP. Esos archivos están excluidos de Git.
  * El engranaje abre ajustes de tema oscuro, tamaño de texto, contraste, movimiento y categorías visibles. Las preferencias se guardan en el navegador y se aplican en todas las páginas y pestañas; el cambio de contraseña está disponible en Seguridad para usuarios con sesión iniciada.

## Catálogo desde APIs (V2)

* La búsqueda local se mantiene. Si una búsqueda no encuentra ítems y se eligió **Videojuegos** o **Películas**, el catálogo consulta IGDB o TMDB y guarda hasta 10 resultados en SQLite. Si ya hay resultados locales, no hace una llamada externa.
* La portada organiza los ítems en secciones por categoría y muestra hasta ocho títulos por sección; **Ver todos** abre el listado completo y paginado de esa categoría.
* La portada incluye seis destacados ordenados por favoritos, cantidad de reseñas y valoración propia. Los usuarios con sesión iniciada pueden alternar favoritos directamente desde las tarjetas.
* Las reseñas y calificaciones se calculan exclusivamente con las reseñas de esta plataforma; no se importa la puntuación externa de los proveedores.
* Crea `.env` a partir de `.env.example` y completa `IGDB_CLIENT_ID`, `IGDB_CLIENT_SECRET` y `TMDB_READ_ACCESS_TOKEN`. No publiques el archivo `.env` ni compartas estas credenciales. IGDB requiere una aplicación Twitch de tipo confidencial y autenticación de dos factores.
* La información de TMDB se elimina del registro al cumplir 170 días sin actualizarse, conservando el ítem interno y sus reseñas/favoritos. Para refrescar los metadatos de los ítems importados, ejecuta `python sync_provider_metadata.py`; el proceso no se ejecuta dentro de Flask.
* TMDB requiere atribución visible y su logo, ya incluidos en el catálogo, y limita la caché de sus datos a seis meses. IGDB permite guardar y servir sus datos localmente para el uso contemplado en su FAQ. Revisa las condiciones vigentes antes de cambiar el propósito del proyecto.
* Las llamadas externas necesitan conexión a Internet. Si falta una credencial o un proveedor falla, el catálogo muestra el error en vez de indicar que la búsqueda tuvo éxito.

### Administración y mapa

* El administrador puede archivar un elemento desde su detalle y restaurarlo desde **Elementos archivados**. Archivar oculta el contenido público, pero conserva reseñas y favoritos, y se mantiene separado del estado de sincronización de OSM. Restaurar un local que OSM ya no incluye no lo hará aparecer públicamente hasta que vuelva a estar activo en la fuente.
* La vista **Locales** incorpora un mapa OpenStreetMap con filtros por área visible. El servidor consulta coordenadas dentro de los límites del mapa y entrega como máximo 250 marcadores por solicitud; al acercar el mapa se pueden explorar zonas densas sin enviar los 124 mil registros al navegador. El catálogo paginado se puede filtrar por los límites actuales.
* Los mosaicos del mapa se sirven desde la infraestructura pública de OpenStreetMap. Conserva la atribución visible y revisa la política de uso de mosaicos antes de una publicación con tráfico relevante; no uses el servicio público para descargas masivas.

### Locales y sincronización semanal

* `python sync_catalog.py` actualiza metadatos de videojuegos/películas y descarga el extracto de Chile de Geofabrik cuando cambió. El extracto pesa alrededor de 353 MB (337 MiB); al procesarlo, PyOsmium usa un índice de ubicaciones en memoria. La sincronización no corre dentro de Flask y no se ejecuta automáticamente hasta que configures una tarea.
* Para agendarla en Windows, crea una tarea semanal en el Programador de tareas (`taskschd.msc`): programa `.\.venv\Scripts\python.exe`, argumento `sync_catalog.py`, y como directorio inicial la raíz del proyecto. Ejecuta primero el comando manualmente para aceptar la descarga inicial y comprobar credenciales.
* Los locales se identifican con IDs OSM, se actualizan sin cambiar el `id_item` y los que ya no aparecen en el extracto quedan inactivos; sus reseñas y favoritos se conservan. Se muestran ubicación/dirección cuando está mapeada y enlaces a OpenStreetMap. Los datos se atribuyen a OpenStreetMap y están bajo ODbL.
* Las fotos se muestran solo si OSM enlaza una imagen de Wikimedia Commons; cada foto incluye un enlace a su ficha con autor y licencia. La mayoría de los locales no tiene una imagen etiquetada y conserva el marcador local. Los locales con foto aparecen primero. Si cambia el importador, la siguiente sincronización vuelve a procesar el extracto aunque no haya cambiado.
* La actualización de locales descarga el extracto completo si cambió; no aplica todavía los archivos diferenciales de Geofabrik. Una ejecución semanal puede transferir alrededor de 353 MB cada vez que el extracto haya cambiado. Considera esto antes de habilitar la tarea automática.
