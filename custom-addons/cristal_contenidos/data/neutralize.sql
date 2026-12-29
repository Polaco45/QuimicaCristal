-- En staging no se publica nada ni se usa el permiso de producción.
UPDATE cristal_contenido_conexion SET token = NULL, publicar_solo = false, salida_sola = false;
