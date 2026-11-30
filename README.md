<!-- Ver con vista previa usando Ctrl + Shift + V -->
# Plataforma de Catálogo y Reseñas (Sprint 1)

Aplicación web desarrollada en **Python + Flask** con base de datos **SQLite** para la visualización de ítems (videojuegos, películas y locales) y gestión de reseñas.

---

## 1. Requisitos previos y herramientas recomendadas

* **Python 3.10 o superior** instalado en el sistema.
* **Git** instalado (para clonar el repositorio y subir cambios).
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

5. **Crear la base de datos SQLite y cargar los datos iniciales:**
   ```cmd
   python database.py
   ```
   *(Esto generará el archivo `catalogo.db` con las tablas y registros de prueba).*

6. **Levantar el servidor local:**
   ```cmd
   python app.py
   ```
   Abre tu navegador en: `[http://127.0.0.1:5000/catalogo](http://127.0.0.1:5000/catalogo)`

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
├── schema.sql           # Script SQL con estructura de tablas y datos semilla
├── catalogo.db          # Archivo de base de datos local (generado por database.py)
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
* **Cómo modificar tablas o datos de prueba:** Si editas `schema.sql`, debes guardar el archivo (`Ctrl + S`) y volver a ejecutar `python database.py` en la terminal para que los cambios se apliquen en `catalogo.db`. **Advertencia:** ejecutar `database.py` borra los datos anteriores y reinicia las tablas desde cero. Haz una copia de `catalogo.db` antes.
* **Extensión de imágenes:** Al agregar fotos en `static/img/`, verifica en el explorador de VS Code que no tengan doble extensión (como `.jpg.jpg`) y que el nombre coincida exacto (mayúsculas/minúsculas) con la ruta en `schema.sql`.
* **HU-01 y HU-02 (registro e inicio de sesión):**
  * El registro está disponible en `/registro`; las contraseñas nuevas se guardan como hash.
  * El inicio y cierre de sesión están disponibles en `/login` y `/logout`. El rol se conserva en `session["rol"]` para las funciones de administrador.
  * Las cuentas de prueba del esquema usan `123456` como contraseña local de desarrollo. No uses esas credenciales en producción.
  * Las rutas `/simular-login`, `/simular-admin` y `/simular-logout` se conservan solo para demos locales. No las expongas en una instalación pública.
  * Al abrir una base existente, se agrega la columna de contraseña sin borrar reseñas, ítems ni favoritos. Las cuentas de prueba conocidas reciben la contraseña local indicada arriba; las demás cuentas antiguas no tienen contraseña y necesitarían un flujo de restablecimiento, que aún no está implementado.
  * Define `SECRET_KEY` como variable de entorno fuera del entorno local.