DROP TABLE IF EXISTS favoritos;
DROP TABLE IF EXISTS resenas;
DROP TABLE IF EXISTS usuarios;
DROP TABLE IF EXISTS items;

CREATE TABLE usuarios (
    id_usuario INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,
    correo TEXT NOT NULL UNIQUE,
    contrasena TEXT NOT NULL,
    rol TEXT NOT NULL DEFAULT 'usuario' CHECK (rol IN ('usuario', 'admin'))
);

CREATE TABLE items (
    id_item INTEGER PRIMARY KEY AUTOINCREMENT,
    titulo TEXT NOT NULL,
    descripcion TEXT NOT NULL,
    categoria TEXT NOT NULL,
    imagen_url TEXT NOT NULL
);

-- No uso ñ para cumplir con los estándares ASCII y evitar problemas de codificación en algunos sistemas
CREATE TABLE resenas (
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

CREATE TABLE favoritos (
    id_favorito INTEGER PRIMARY KEY AUTOINCREMENT,
    id_usuario INTEGER NOT NULL,
    id_item INTEGER NOT NULL,
    fecha TIMESTAMP DEFAULT (datetime('now', 'localtime')),
    UNIQUE(id_usuario, id_item),
    FOREIGN KEY (id_usuario) REFERENCES usuarios(id_usuario) ON DELETE CASCADE,
    FOREIGN KEY (id_item) REFERENCES items(id_item) ON DELETE CASCADE
);

-- Usuarios de prueba para las llaves foráneas
-- Contrasena de las cuentas de prueba: 123456. Solo para desarrollo local.
INSERT INTO usuarios (nombre, correo, contrasena, rol) VALUES
('Fabio', 'fabio@ejemplo.cl', 'pbkdf2:sha256:1000000$HZXoyFq9sGcBofzr$9a123e6b44bdcb51d73aeac75e0032dccc25913e8579b7794ec2a556bb4d0afb', 'usuario'),
('Bryan Hodukavich', 'bryan@ejemplo.cl', 'pbkdf2:sha256:1000000$HZXoyFq9sGcBofzr$9a123e6b44bdcb51d73aeac75e0032dccc25913e8579b7794ec2a556bb4d0afb', 'usuario'),
('Diego Churrasco', 'diego@ejemplo.cl', 'pbkdf2:sha256:1000000$HZXoyFq9sGcBofzr$9a123e6b44bdcb51d73aeac75e0032dccc25913e8579b7794ec2a556bb4d0afb', 'usuario'),
('Admin', 'admin@ejemplo.cl', 'pbkdf2:sha256:1000000$HZXoyFq9sGcBofzr$9a123e6b44bdcb51d73aeac75e0032dccc25913e8579b7794ec2a556bb4d0afb', 'admin');

-- 3 Ítems del catálogo
INSERT INTO items (titulo, descripcion, categoria, imagen_url) VALUES
('Elden Ring', 'RPG de acción en mundo abierto ambientado en las Tierras Intermedias.', 'Videojuegos', '/static/img/elden.jpg'),
('Resident Evil', 'Nueva entrega cinematográfica de terror y supervivencia inspirada en la icónica saga de Capcom.', 'Películas', '/static/img/resident.jpg'),
('La Bota', 'Reconocido local gastronómico y cervecería en Isla Teja, Valdivia.', 'Locales', '/static/img/labota.jpg');

-- 3 Reseñas de prueba (una por cada ítem)
INSERT INTO resenas (id_usuario, id_item, calificacion, comentario) VALUES
(1, 1, 5, 'GOTY absoluto, me salvó la vida'),
(2, 2, 4, 'científicos de mrd'),
(3, 3, 5, 'Buenisimas las papas joder');