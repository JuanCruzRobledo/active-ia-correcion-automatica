# Integración servidor a servidor

Active Buddy configura Active-IA por `/api/v1/integracion` con una clave de servicio.
La clave no sirve en ningún otro endpoint.

## Activarla

1. Generar la clave y su hash:

   ```bash
   python -c "import secrets,hashlib; k=secrets.token_urlsafe(48); print(k); print(hashlib.sha256(k.encode()).hexdigest())"
   ```

2. En Active-IA, `SERVICE_KEY_HASHES` = el hash (segunda línea). Redesplegar.
3. En Active Buddy, guardar la clave (primera línea) como secreto del servidor.

Sin `SERVICE_KEY_HASHES` la integración responde 404. Para rotar, poner los dos
hashes separados por coma, cambiar la clave en Active Buddy y quitar el viejo.

## Qué puede

Probar la conexión, leer universidades, materias, comisiones, tutores y
coordinadores, crear o vincular esa estructura y sumar asignaciones.

No borra, no quita asignaciones, no pisa datos distintos (responde `conflicto`),
no da ADMIN ni GESTOR, no toca superadmins, contraseñas, claves de IA, entregas
ni correcciones. Los cambios quedan en `actividades`.

## Rúbricas, corrección y publicación

Con la misma clave, Active Buddy además crea y edita rúbricas, sube entregas, las corrige
(o carga una corrección hecha afuera), edita la nota y publica en Moodle. Las rutas están en
`/api/v1/integracion/universidades/{u}/…` (ver `routers/integracion_correccion.py`).

- Donde la acción es de una persona viaja `tutor_id`: se usan **sus** permisos, **su** clave de
  IA y **sus** credenciales de Moodle. Cada tutor las tiene que tener cargadas en Active-IA.
- Como la clave puede publicar notas en nombre de un tutor, tratala como una credencial de
  producción y rotala si se filtra.
- El alumno llega seudonimizado. `nombre_para_devolucion` se guarda sólo en el registro del
  envío y se usa en el PDF.
