-- Development-only sample accounts; their password is 123456.
INSERT OR IGNORE INTO usuarios (id_usuario, nombre, correo, contrasena, rol)
VALUES
    (1, 'Fabio', 'fabio@ejemplo.cl', 'pbkdf2:sha256:1000000$HZXoyFq9sGcBofzr$9a123e6b44bdcb51d73aeac75e0032dccc25913e8579b7794ec2a556bb4d0afb', 'usuario'),
    (2, 'Bryan Hodukavich', 'bryan@ejemplo.cl', 'pbkdf2:sha256:1000000$HZXoyFq9sGcBofzr$9a123e6b44bdcb51d73aeac75e0032dccc25913e8579b7794ec2a556bb4d0afb', 'usuario'),
    (3, 'Diego Churrasco', 'diego@ejemplo.cl', 'pbkdf2:sha256:1000000$HZXoyFq9sGcBofzr$9a123e6b44bdcb51d73aeac75e0032dccc25913e8579b7794ec2a556bb4d0afb', 'usuario'),
    (4, 'Admin', 'admin@ejemplo.cl', 'pbkdf2:sha256:1000000$HZXoyFq9sGcBofzr$9a123e6b44bdcb51d73aeac75e0032dccc25913e8579b7794ec2a556bb4d0afb', 'admin');

INSERT OR IGNORE INTO items (id_item, titulo, descripcion, categoria, imagen_url)
VALUES
    (1, 'Elden Ring', 'RPG de acción en mundo abierto ambientado en las Tierras Intermedias.', 'Videojuegos', '/static/img/elden.jpg'),
    (2, 'Resident Evil', 'Nueva entrega cinematográfica de terror y supervivencia inspirada en la icónica saga de Capcom.', 'Películas', '/static/img/resident.jpg'),
    (3, 'La Bota', 'Reconocido local gastronómico y cervecería en Isla Teja, Valdivia.', 'Locales', '/static/img/labota.jpg');

INSERT OR IGNORE INTO resenas (id_resena, id_usuario, id_item, calificacion, comentario)
VALUES
    (1, 1, 1, 5, 'GOTY absoluto, me salvó la vida'),
    (2, 2, 2, 4, 'científicos de mrd'),
    (3, 3, 3, 5, 'Buenisimas las papas joder');
