CREATE TABLE IF NOT EXISTS usuarios (
    id_usuario INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,
    correo TEXT NOT NULL UNIQUE,
    contrasena TEXT NOT NULL,
    foto_perfil TEXT,
    email_verificado INTEGER NOT NULL DEFAULT 1 CHECK (email_verificado IN (0, 1)),
    rol TEXT NOT NULL DEFAULT 'usuario' CHECK (rol IN ('usuario', 'admin'))
);

CREATE TABLE IF NOT EXISTS items (
    id_item INTEGER PRIMARY KEY AUTOINCREMENT,
    titulo TEXT NOT NULL,
    descripcion TEXT NOT NULL,
    categoria TEXT NOT NULL,
    imagen_url TEXT NOT NULL,
    fuente TEXT,
    id_externo TEXT,
    actualizado_fuente TEXT,
    ubicacion TEXT,
    latitud REAL,
    longitud REAL,
    activo INTEGER NOT NULL DEFAULT 1,
    archivado INTEGER NOT NULL DEFAULT 0
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_items_fuente_id_externo
ON items (fuente, id_externo);

CREATE INDEX IF NOT EXISTS idx_items_activo_categoria
ON items (activo, archivado, categoria);

CREATE INDEX IF NOT EXISTS idx_items_locales_coords
ON items (categoria, activo, archivado, latitud, longitud);

CREATE TABLE IF NOT EXISTS account_tokens (
    id_token INTEGER PRIMARY KEY AUTOINCREMENT,
    id_usuario INTEGER NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('verificacion', 'recuperacion')),
    token_hash TEXT NOT NULL UNIQUE,
    vence_en TEXT NOT NULL,
    FOREIGN KEY (id_usuario) REFERENCES usuarios(id_usuario) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_account_tokens_expiry
ON account_tokens (tipo, vence_en);

CREATE TABLE IF NOT EXISTS app_migrations (
    version TEXT PRIMARY KEY,
    aplicado_en TEXT NOT NULL DEFAULT (datetime('now'))
);

-- No uso ñ para cumplir con los estándares ASCII y evitar problemas de codificación en algunos sistemas
CREATE TABLE IF NOT EXISTS resenas (
    id_resena INTEGER PRIMARY KEY AUTOINCREMENT,
    id_usuario INTEGER NOT NULL,
    id_item INTEGER NOT NULL,
    calificacion INTEGER NOT NULL CHECK (calificacion BETWEEN 1 AND 5),
    comentario TEXT NOT NULL,
    reportada INTEGER NOT NULL DEFAULT 0,
    fecha TIMESTAMP DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (id_usuario) REFERENCES usuarios(id_usuario) ON DELETE CASCADE,
    FOREIGN KEY (id_item) REFERENCES items(id_item) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS favoritos (
    id_favorito INTEGER PRIMARY KEY AUTOINCREMENT,
    id_usuario INTEGER NOT NULL,
    id_item INTEGER NOT NULL,
    fecha TIMESTAMP DEFAULT (datetime('now', 'localtime')),
    UNIQUE(id_usuario, id_item),
    FOREIGN KEY (id_usuario) REFERENCES usuarios(id_usuario) ON DELETE CASCADE,
    FOREIGN KEY (id_item) REFERENCES items(id_item) ON DELETE CASCADE
);