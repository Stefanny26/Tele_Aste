# Instalación e integración de Asterisk con PostgreSQL mediante Docker

## 1. Información del servidor

| Parámetro | Valor |
|---|---|
| Alias SSH | `Asterisk_2` |
| Hostname | `asteriks` |
| Dirección IP | `10.1.3.38` |
| Usuario | `tglabs` |
| Sistema operativo | Ubuntu 26.04 LTS (Resolute) |
| Kernel en ejecución | `7.0.0-44-generic` |
| Kernel actualizado disponible | `7.0.0-48-generic` |
| Asterisk | `24.0.0` |
| Servicio Asterisk | Activo |
| Interfaz de red | `ens18` |
| Directorio de configuración | `/etc/asterisk` |

Conexión SSH:

```bash
ssh Asterisk_2
```

Configuración del alias SSH:

```sshconfig
Host Asterisk_2
  HostName 10.1.3.38
  User tglabs
```

## 2. Objetivo

Implementar PostgreSQL mediante Docker e integrarlo con Asterisk para administrar y consultar información de extensiones SIP.

La primera etapa se centrará en utilizar PostgreSQL como backend de configuración dinámica para los objetos PJSIP mediante Realtime.

Posteriormente se evaluará la administración del dialplan mediante PostgreSQL, manteniendo inicialmente su configuración en los archivos locales de Asterisk.

Objetivos específicos:

- Instalar Docker Engine y Docker Compose.
- Ejecutar PostgreSQL dentro de un contenedor Docker.
- Mantener los datos mediante un volumen persistente.
- Conectar Asterisk con PostgreSQL.
- Configurar PJSIP Realtime mediante Sorcery.
- Crear y administrar extensiones SIP desde PostgreSQL.
- Registrar teléfonos SIP y realizar pruebas de llamadas.
- Documentar las operaciones de administración mediante SQL.

## 3. Arquitectura

La arquitectura implementada utiliza los siguientes componentes:

| Componente | Implementación |
|---|---|
| Servidor | Ubuntu 26.04 LTS |
| Central telefónica | Asterisk 24.0.0 nativo |
| Base de datos | PostgreSQL 16.16 |
| Contenedor | Docker |
| Orquestación | Docker Compose |
| Persistencia | Volumen Docker `asterisk_pgdata` |
| Controlador PostgreSQL | `res_config_pgsql.so` |
| Integración PJSIP | Sorcery y Realtime |
| Comunicación PostgreSQL | TCP mediante `127.0.0.1:5432` |

### 3.1. Decisión de arquitectura

Asterisk permanece instalado directamente en Ubuntu como servicio nativo.

Únicamente PostgreSQL se ejecuta dentro de Docker.

Esta decisión permite mantener la central telefónica independiente del ciclo de vida del contenedor de base de datos y evita modificar innecesariamente los servicios de telefonía existentes.

El puerto PostgreSQL se publica únicamente en la interfaz loopback:

```text
127.0.0.1:5432
```

Por tanto, PostgreSQL no queda expuesto directamente a la red LAN mediante este puerto.

## 4. Inspección inicial del sistema

Antes de instalar Docker y configurar PostgreSQL, se verificó el estado del servidor y de Asterisk.

### 4.1. Información del sistema

Comandos utilizados:

```bash
echo "===== SISTEMA OPERATIVO ====="
cat /etc/os-release

echo "===== VERSION DEL KERNEL ====="
uname -r

echo "===== VERSION DE ASTERISK ====="
asterisk -V

echo "===== ESTADO DE ASTERISK ====="
sudo systemctl status asterisk --no-pager

echo "===== DOCKER ====="
docker --version

echo "===== DOCKER COMPOSE ====="
docker compose version

echo "===== DIRECCIONES IP ====="
ip -br addr

echo "===== ARQUITECTURA ====="
dpkg --print-architecture

echo "===== PAQUETES RELACIONADOS CON DOCKER ====="
dpkg -l | grep -Ei 'docker|containerd|runc|podman'

echo "===== ESTADO DEL FIREWALL ====="
sudo ufw status verbose

echo "===== ESPACIO DISPONIBLE ====="
df -h /
```

### 4.2. Resultados

Se identificaron las siguientes condiciones:

- Sistema operativo Ubuntu 26.04 LTS.
- Arquitectura `amd64`.
- Asterisk 24.0.0 instalado nativamente.
- Servicio Asterisk activo.
- Interfaz de red `ens18`.
- UFW inactivo.
- No existía una instalación previa de Docker que debiera conservarse.

### 4.3. Actualización pendiente del kernel

Durante la instalación se identificó una actualización pendiente:

- Kernel en ejecución: `7.0.0-44-generic`.
- Kernel actualizado disponible: `7.0.0-48-generic`.

No se reinició el servidor durante el procedimiento.

El reinicio se planificará posteriormente para una ventana de mantenimiento.

## 5. Instalación de Docker

### 5.1. Preparación de dependencias

Se ejecutó:

```bash
sudo apt update
sudo apt install -y ca-certificates curl
```

Resultado: dependencias instaladas o actualizadas correctamente.

### 5.2. Instalación de la llave oficial

Se descargó la llave GPG oficial de Docker:

```bash
sudo install -m 0755 -d /etc/apt/keyrings

sudo curl -fsSL \
  https://download.docker.com/linux/ubuntu/gpg \
  -o /etc/apt/keyrings/docker.asc

sudo chmod a+r /etc/apt/keyrings/docker.asc
```

Resultado: llave descargada y permisos configurados correctamente.

### 5.3. Configuración del repositorio oficial

Se agregó el repositorio oficial de Docker para Ubuntu:

- Distribución: `resolute`.
- Arquitectura: `amd64`.
- Repositorio: `https://download.docker.com/linux/ubuntu`.

Se actualizó el índice de paquetes:

```bash
sudo apt update
```

Se verificó la disponibilidad de Docker:

```bash
apt-cache policy docker-ce
```

Versión candidata encontrada:

```text
5:29.10.2-1~ubuntu.26.04~resolute
```

### 5.4. Instalación de Docker Engine y Compose

Se ejecutó:

```bash
sudo apt install -y \
  docker-ce \
  docker-ce-cli \
  containerd.io \
  docker-buildx-plugin \
  docker-compose-plugin
```

Paquetes instalados:

- `docker-ce`
- `docker-ce-cli`
- `containerd.io`
- `docker-buildx-plugin`
- `docker-compose-plugin`
- Dependencias adicionales.

### 5.5. Verificación de Docker

Se verificó el estado del servicio:

```bash
sudo systemctl status docker --no-pager
```

Resultado:

```text
active (running)
```

Versiones:

```bash
docker --version
docker compose version
```

Resultados:

- Docker Engine: `29.10.2`.
- Docker Compose: `v5.8.1`.

### 5.6. Prueba de funcionamiento

Se ejecutó el contenedor de prueba oficial:

```bash
sudo docker run --rm hello-world
```

Resultado: la imagen se descargó y el contenedor se ejecutó correctamente.

**Conclusión:** Docker Engine y Docker Compose quedaron instalados y operativos.

## 6. Instalación de PostgreSQL en Docker

### 6.1. Verificación previa

Se comprobó que no había contenedores existentes y que el puerto 5432 estaba libre:

```bash
sudo docker ps -a

sudo ss -lntp | grep ':5432' \
  || echo "Puerto 5432 disponible"
```

Resultado: puerto disponible.

### 6.2. Directorio y credenciales

Se creó el directorio:

```text
~/asterisk-postgres
```

Se generó una contraseña aleatoria y se almacenó en el archivo `.env`, con permisos restringidos:

```bash
umask 077

printf 'POSTGRES_PASSWORD=%s\n' \
  "$(openssl rand -hex 32)" > .env

chmod 600 .env
```

El archivo `.env` contiene la contraseña y no debe compartirse ni incluirse en documentación pública.

### 6.3. Configuración Docker Compose

Se creó el archivo `compose.yaml` con esta configuración:

- Imagen: `postgres:16-alpine`.
- Contenedor: `asterisk-postgres`.
- Base de datos: `asterisk`.
- Usuario: `asterisk`.
- Puerto: `127.0.0.1:5432:5432`.
- Volumen persistente: `asterisk_pgdata`.
- Política de reinicio: `unless-stopped`.
- Healthcheck mediante `pg_isready`.

Configuración utilizada:

```yaml
services:
  db:
    image: postgres:16-alpine
    container_name: asterisk-postgres
    restart: unless-stopped
    environment:
      POSTGRES_DB: asterisk
      POSTGRES_USER: asterisk
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}
    ports:
      - "127.0.0.1:5432:5432"
    volumes:
      - asterisk_pgdata:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U asterisk -d asterisk"]
      interval: 10s
      timeout: 5s
      retries: 5

volumes:
  asterisk_pgdata:
```

### 6.4. Despliegue

Se ejecutó:

```bash
sudo docker compose up -d
```

Resultado:

- Imagen descargada correctamente.
- Red Docker creada.
- Volumen persistente creado.
- Contenedor iniciado correctamente.

### 6.5. Primera prueba de conexión

Se ejecutó:

```bash
sudo docker exec -it asterisk-postgres \
  pg_isready -U asterisk -d asterisk
```

Resultado:

```text
/run/postgresql:5432 - accepting connections
```

### 6.6. Verificación del contenedor

Se ejecutó:

```bash
sudo docker compose ps
```

Resultado: contenedor en estado `Up` y `healthy`.

Se verificó la versión de PostgreSQL:

```bash
sudo docker exec -it asterisk-postgres \
  psql -U asterisk -d asterisk \
  -c "SELECT version();"
```

Resultado:

```text
PostgreSQL 16.16 on x86_64-pc-linux-musl
```

Se verificaron la base de datos y el usuario:

```bash
sudo docker exec -it asterisk-postgres \
  psql -U asterisk -d asterisk \
  -c "SELECT current_database(), current_user;"
```

Resultado:

- Base de datos: `asterisk`.
- Usuario: `asterisk`.

### 6.7. Verificación de disponibilidad

Se repitió la prueba:

```bash
sudo docker exec -it asterisk-postgres \
  pg_isready -U asterisk -d asterisk
```

Resultado:

```text
/run/postgresql:5432 - accepting connections
```

**Conclusión:** PostgreSQL 16.16 está instalado, saludable y operativo dentro de Docker, con persistencia de datos y acceso TCP restringido a localhost.

## 7. Preparación e importación del esquema Realtime

### 7.1. Descarga del esquema oficial

Se descargó el esquema SQL correspondiente a la versión instalada de Asterisk 24.0.0.

Repositorio oficial:

```text
https://raw.githubusercontent.com/asterisk/asterisk/24.0.0/contrib/realtime/postgresql/postgresql_config.sql
```

Comando:

```bash
cd ~/asterisk-postgres

curl -fL \
  https://raw.githubusercontent.com/asterisk/asterisk/24.0.0/contrib/realtime/postgresql/postgresql_config.sql \
  -o postgresql_config.sql
```

### 7.2. Verificación del archivo

Se ejecutaron:

```bash
ls -lh postgresql_config.sql

wc -l postgresql_config.sql

sha256sum postgresql_config.sql
```

Resultados:

- Archivo: `postgresql_config.sql`.
- Tamaño: 70.327 bytes.
- Líneas: 1.938.
- SHA256:

```text
0f267d3a45c27d72fdc24e62ed5a8c895b7116bcaade2c883e34579d3f1f97a5
```

### 7.3. Importación del esquema

Se importó el esquema oficial en la base de datos `asterisk`, utilizando el contenedor PostgreSQL.

La importación se ejecutó con control de errores mediante `ON_ERROR_STOP=1`.

Resultado:

- Importación finalizada correctamente.
- Transacción completada con `COMMIT`.
- No se reportaron errores.
- Se crearon 29 tablas.

**Importante:** el esquema ya está importado. No volver a ejecutar el archivo SQL sobre esta base de datos sin evaluar previamente las consecuencias.

### 7.4. Verificación de las tablas

Se ingresó a PostgreSQL:

```bash
sudo docker exec -it asterisk-postgres \
  psql -U asterisk -d asterisk
```

Dentro de PostgreSQL:

```sql
\dt
```

Se identificaron 29 tablas.

Entre las principales:

| Tabla | Función |
|---|---|
| `ps_endpoints` | Configuración de endpoints PJSIP. |
| `ps_auths` | Configuración de autenticación SIP. |
| `ps_aors` | Direcciones y contactos de registro. |
| `ps_contacts` | Contactos registrados dinámicamente. |
| `ps_transports` | Configuración de transportes PJSIP. |
| `ps_endpoint_id_ips` | Identificación de endpoints por dirección IP. |
| `extensions` | Reglas del dialplan. |
| `voicemail` | Configuración de buzones de voz. |

### 7.5. Verificación de la versión del esquema

Se ejecutó:

```sql
SELECT * FROM alembic_version;
```

Resultado:

```text
2b45fd748a4f
```

**Conclusión:** el esquema oficial de Asterisk 24.0.0 está importado y las tablas necesarias para PJSIP Realtime están disponibles.

## 8. Diagnóstico inicial de Asterisk

### 8.1. Verificación de módulos

Se ejecutaron:

```bash
sudo asterisk -rx "module show like res_config_pgsql"

sudo asterisk -rx "module show like res_pjsip"

sudo asterisk -rx "core show version"
```

Resultados:

- `res_config_pgsql.so`: disponible y cargado.
- `res_pjsip.so`: activo.
- 47 módulos PJSIP cargados.
- Asterisk 24.0.0.

También se identificaron los módulos Sorcery:

- `func_sorcery.so`
- `res_sorcery_astdb.so`
- `res_sorcery_config.so`
- `res_sorcery_memory.so`
- `res_sorcery_memory_cache.so`
- `res_sorcery_realtime.so`

### 8.2. Revisión de los archivos de configuración

Se revisaron los siguientes archivos:

- `/etc/asterisk/pjsip.conf`
- `/etc/asterisk/sorcery.conf`
- `/etc/asterisk/extconfig.conf`
- `/etc/asterisk/res_pgsql.conf`

En la configuración inicial:

- `res_pgsql.conf` tenía los parámetros de conexión comentados.
- `extconfig.conf` tenía los mapeos de ejemplo comentados.
- `sorcery.conf` tenía los mapeos PJSIP comentados.
- `pjsip.conf` no tenía secciones activas de transporte ni endpoints.

### 8.3. Estado inicial de PJSIP

Se ejecutaron:

```bash
sudo asterisk -rx "pjsip show endpoints"

sudo asterisk -rx "pjsip show transports"

sudo asterisk -rx "pjsip show aors"
```

Resultados:

```text
No objects found.
```

Interpretación: en el diagnóstico inicial no había endpoints, transportes ni AOR cargados.

Se debe definir un transporte antes de poder realizar pruebas de registro SIP.

### 8.4. Usuario del proceso Asterisk

Se ejecutó:

```bash
ps -eo user,group,pid,comm | grep '[a]sterisk'
```

Resultado observado:

```text
root root 15989 /usr/sbin/asterisk
```

Por tanto, el proceso Asterisk se ejecutaba como `root` en el momento de la comprobación.

**Conclusión:** Asterisk tenía los módulos necesarios, pero todavía no estaba configurado para consultar PostgreSQL mediante Realtime.

## 9. Configuración de PostgreSQL en Asterisk

### 9.1. Revisión inicial de res_pgsql.conf

Se revisó:

```text
/etc/asterisk/res_pgsql.conf
```

Inicialmente, los parámetros de conexión estaban comentados y utilizaban valores de ejemplo.

### 9.2. Configuración de la conexión

Se editó el archivo:

```bash
sudo nano /etc/asterisk/res_pgsql.conf
```

Se configuraron los siguientes parámetros:

```ini
[general]
hostname=127.0.0.1
port=5432
dbname=asterisk
user=asterisk
password=[CONFIGURADA]
appname=asterisk
requirements=warn
```

La contraseña corresponde a la configurada para el usuario PostgreSQL `asterisk`.

No debe incluirse su valor real en documentación compartida.

### 9.3. Corrección del parámetro appname

Se eliminó el comentario que acompañaba al parámetro `appname`:

```bash
sudo sed -i 's/^appname=.*/appname=asterisk/' \
  /etc/asterisk/res_pgsql.conf
```

Resultado:

```ini
appname=asterisk
```

### 9.4. Protección del archivo

Se restringieron los permisos:

```bash
sudo chmod 600 /etc/asterisk/res_pgsql.conf
```

Esto limita el acceso al archivo, que contiene las credenciales de PostgreSQL.

### 9.5. Verificación de la contraseña

Se comprobó que existiera una contraseña configurada sin revelar su contenido:

```bash
sudo grep -q '^password=.' /etc/asterisk/res_pgsql.conf \
  && echo "Password configurada" \
  || echo "Falta configurar password"
```

Resultado:

```text
Password configurada
```

Para revisar el archivo sin mostrar la contraseña:

```bash
sudo sed -E 's/^(password=).*/\1[REDACTADA]/' \
  /etc/asterisk/res_pgsql.conf
```

**Conclusión:** `res_pgsql.conf` quedó configurado para conectar Asterisk con PostgreSQL mediante TCP local.

## 10. Verificación de conectividad entre Ubuntu, PostgreSQL y Asterisk

### 10.1. Instalación del cliente PostgreSQL

Inicialmente, Ubuntu no tenía instalado el comando `psql`.

Se instaló el cliente:

```bash
sudo apt update

sudo apt install -y postgresql-client
```

Se verificó:

```bash
psql --version
```

### 10.2. Prueba de conexión desde Ubuntu

Se ejecutó:

```bash
psql -h 127.0.0.1 \
  -p 5432 \
  -U asterisk \
  -d asterisk \
  -W \
  -c "SELECT current_database(), current_user;"
```

Se introdujo la contraseña cuando fue solicitada.

Resultado:

```text
 current_database | current_user
------------------+--------------
 asterisk         | asterisk
(1 row)
```

Esto confirmó que Ubuntu puede conectarse a PostgreSQL mediante TCP y que las credenciales son válidas.

### 10.3. Recarga del módulo PostgreSQL en Asterisk

Se ejecutó:

```bash
sudo asterisk -rx "module reload res_config_pgsql.so"
```

Resultado:

```text
Module 'res_config_pgsql.so' reloaded successfully.
```

No fue necesario reiniciar el servicio completo de Asterisk.

### 10.4. Verificación de la conexión desde Asterisk

Se ejecutó:

```bash
sudo asterisk -rx "realtime show pgsql status"
```

Resultado:

```text
Connected to asterisk@127.0.0.1, port 5432 with username asterisk for 4 seconds
```

### 10.5. Verificación del módulo

Se ejecutó:

```bash
sudo asterisk -rx "module show like res_config_pgsql.so"
```

Resultado:

```text
Module                         Description                              Use Count  Status   Support Level
res_config_pgsql.so            PostgreSQL RealTime Configuration Driver 0          Running  extended

1 modules loaded
```

### 10.6. Conclusión de la conexión

Se confirmó que:

- PostgreSQL 16.16 está funcionando dentro de Docker.
- La base de datos `asterisk` está disponible.
- El usuario `asterisk` puede autenticarse correctamente.
- Ubuntu puede conectarse a PostgreSQL mediante TCP.
- Asterisk 24.0.0 tiene cargado el módulo `res_config_pgsql.so`.
- Asterisk establece conexión correctamente con PostgreSQL.

**Resultado: conexión PostgreSQL–Asterisk operativa.**

Todavía no se ha configurado ni validado la lectura de endpoints PJSIP desde las tablas Realtime.

## 11. Preparación para configurar PJSIP Realtime

### 11.1. Objetivo

Configurar Asterisk para consultar en PostgreSQL los objetos PJSIP correspondientes a las extensiones.

Se utilizarán inicialmente las siguientes tablas:

| Tabla PostgreSQL | Objeto PJSIP |
|---|---|
| `ps_endpoints` | endpoint |
| `ps_auths` | auth |
| `ps_aors` | aor |

La configuración se realizará mediante:

- `extconfig.conf`
- `sorcery.conf`
- `pjsip.conf`

### 11.2. Respaldos de configuración

Antes de modificar los archivos se crearon copias de seguridad.

Comandos ejecutados:

```bash
sudo cp -a /etc/asterisk/extconfig.conf \
  /etc/asterisk/extconfig.conf.bak

sudo cp -a /etc/asterisk/sorcery.conf \
  /etc/asterisk/sorcery.conf.bak
```

### 11.3. Verificación de respaldos

Se ejecutó:

```bash
ls -l /etc/asterisk/extconfig.conf*

ls -l /etc/asterisk/sorcery.conf*
```

Resultado:

- `/etc/asterisk/extconfig.conf.bak`: creado.
- `/etc/asterisk/sorcery.conf.bak`: creado.

Los respaldos conservan los archivos originales antes de realizar las modificaciones de Realtime.

**Conclusión:** los archivos de configuración están respaldados y listos para su modificación.

## 12. Configuración de extconfig.conf

**Estado: pendiente.**

Se configurarán los mapeos de las familias PJSIP hacia las tablas PostgreSQL.

Archivo:

```text
/etc/asterisk/extconfig.conf
```

Configuración prevista:

```ini
ps_endpoints => pgsql,asterisk,ps_endpoints
ps_auths => pgsql,asterisk,ps_auths
ps_aors => pgsql,asterisk,ps_aors
```

Estos mapeos permitirán que el controlador Realtime utilice las tablas correspondientes.

Se verificará la sintaxis y el comportamiento después de guardar los cambios.

## 13. Configuración de sorcery.conf

**Estado: pendiente.**

Se configurará el backend Realtime para los objetos PJSIP.

Archivo:

```text
/etc/asterisk/sorcery.conf
```

Configuración prevista:

```ini
[res_pjsip]
endpoint=realtime,ps_endpoints
auth=realtime,ps_auths
aor=realtime,ps_aors
```

Esta configuración indicará a Sorcery que los objetos `endpoint`, `auth` y `aor` se consultarán mediante el backend Realtime.

Después de modificar el archivo se comprobará que Asterisk reconoce los mapeos.

## 14. Configuración del transporte PJSIP

**Estado: pendiente.**

Se mantendrá el transporte definido localmente en:

```text
/etc/asterisk/pjsip.conf
```

Se configurará un transporte UDP.

Antes de definir la dirección de escucha se verificará:

- Dirección IP del servidor.
- Interfaz de red.
- Puerto SIP disponible.
- Alcance de los dispositivos que se registrarán.
- Configuración de NAT, si corresponde.

El transporte se mantendrá inicialmente en el archivo local y no se administrará mediante PostgreSQL.

## 15. Creación de la primera extensión en PostgreSQL

**Estado: pendiente.**

Se creará una extensión de prueba mediante registros relacionados en:

- `ps_endpoints`
- `ps_auths`
- `ps_aors`

Se comprobará que los identificadores y las relaciones entre los objetos sean correctos.

La contraseña SIP de la extensión será diferente de la contraseña de acceso a PostgreSQL.

No se reutilizarán credenciales administrativas de la base de datos para autenticar teléfonos SIP.

## 16. Verificación de PJSIP Realtime y registro SIP

**Estado: pendiente.**

### 16.1. Verificación del endpoint

Se consultará el endpoint desde la CLI de Asterisk:

```bash
sudo asterisk -rx "pjsip show endpoint 100"
```

También se consultarán los endpoints disponibles:

```bash
sudo asterisk -rx "pjsip show endpoints"
```

Objetivo: confirmar que Asterisk puede leer el endpoint almacenado en PostgreSQL.

### 16.2. Registro del teléfono SIP

Una vez validado el endpoint:

1. Configurar un teléfono SIP o softphone.
2. Introducir el usuario de la extensión.
3. Introducir la contraseña SIP correspondiente.
4. Configurar la dirección del servidor Asterisk.
5. Comprobar el registro desde Asterisk.

### 16.3. Pruebas de llamadas

Se realizarán pruebas para comprobar:

- Registro correcto del dispositivo.
- Llamadas entre extensiones.
- Audio bidireccional.
- Funcionamiento del transporte SIP.
- Comportamiento de la autenticación.

Los errores se revisarán mediante los registros de Asterisk y la CLI PJSIP.

## 17. Administración de extensiones mediante SQL

**Estado: pendiente.**

Cuando PJSIP Realtime esté funcionando correctamente, se documentarán las operaciones de administración de extensiones.

Se incluirán procedimientos para:

- Crear extensiones.
- Consultar extensiones existentes.
- Modificar parámetros de endpoints.
- Cambiar credenciales SIP.
- Modificar parámetros de AOR.
- Eliminar extensiones.
- Verificar los cambios desde Asterisk.

Se mantendrá la integridad entre los objetos `endpoint`, `auth` y `aor`.

También se documentarán los respaldos de la base de datos y los procedimientos de recuperación.

## 18. Evaluación del dialplan dinámico

**Estado: pendiente de evaluación.**

Una extensión PJSIP y una extensión del dialplan son elementos diferentes.

- **PJSIP:** administra los objetos de comunicación y registro, como `endpoint`, `auth` y `aor`.
- **Dialplan:** determina qué sucede cuando un usuario marca un número telefónico.

La tabla PostgreSQL `extensions` se evaluará en una etapa independiente.

No se habilitará el dialplan dinámico durante la primera implementación.

La configuración inicial del dialplan permanecerá en los archivos locales de Asterisk.

## 19. Consideraciones técnicas y de seguridad

### 19.1. Separación de servicios

Asterisk permanece instalado de forma nativa y PostgreSQL se ejecuta dentro de Docker.

Esta arquitectura permite administrar ambos servicios de forma independiente.

### 19.2. Protección de credenciales

Los siguientes archivos contienen información sensible:

- `~/asterisk-postgres/.env`
- `/etc/asterisk/res_pgsql.conf`

No deben compartirse públicamente ni incluirse en repositorios sin protección.

### 19.3. Persistencia de PostgreSQL

Los datos se almacenan en el volumen Docker:

```text
asterisk_pgdata
```

No se debe eliminar este volumen durante operaciones de mantenimiento sin contar previamente con un respaldo.

### 19.4. Contraseñas y archivo .env

La contraseña de PostgreSQL se generó inicialmente en `.env`.

Posteriormente se estableció la contraseña del usuario `asterisk` mediante PostgreSQL y se configuró en `res_pgsql.conf`.

El cambio de contraseña en PostgreSQL no actualiza automáticamente el archivo `.env`.

Se debe verificar y sincronizar de forma segura el valor de `POSTGRES_PASSWORD` con la contraseña actual del usuario de PostgreSQL para facilitar futuras recreaciones del contenedor.

No se deben mostrar las contraseñas durante esta operación.

### 19.5. Transporte SIP

Aunque el esquema PostgreSQL contiene la tabla `ps_transports`, inicialmente se mantendrá el transporte en `pjsip.conf`.

La existencia de una tabla no significa que Asterisk ya esté utilizándola.

### 19.6. Dialplan

La administración de endpoints PJSIP mediante Realtime no implica que el dialplan también esté administrado desde PostgreSQL.

La integración del dialplan se analizará de forma independiente.

## 20. Estado general del proyecto

| Etapa | Estado |
|---|---|
| Inspección inicial del servidor | Completada |
| Instalación de Docker | Completada |
| Instalación de Docker Compose | Completada |
| Despliegue de PostgreSQL | Completado |
| Verificación de persistencia y disponibilidad | Completada |
| Descarga del esquema oficial Asterisk 24 | Completada |
| Importación de las tablas Realtime | Completada |
| Verificación del módulo PostgreSQL | Completada |
| Configuración de `res_pgsql.conf` | Completada |
| Conexión TCP desde Ubuntu | Completada |
| Conexión PostgreSQL desde Asterisk | Completada |
| Respaldos de `extconfig.conf` y `sorcery.conf` | Completados |
| Configuración de `extconfig.conf` | Pendiente |
| Configuración de `sorcery.conf` | Pendiente |
| Configuración del transporte UDP | Pendiente |
| Creación de extensión de prueba | Pendiente |
| Registro de teléfono SIP | Pendiente |
| Pruebas de llamadas | Pendiente |
| Administración de extensiones mediante SQL | Pendiente |
| Evaluación del dialplan dinámico | Pendiente |

**Estado actual:** PostgreSQL está instalado y funcionando en Docker. Asterisk 24.0.0 establece conexión correctamente con la base de datos. La siguiente etapa consiste en activar PJSIP Realtime mediante los archivos `extconfig.conf` y `sorcery.conf`, y posteriormente crear y probar la primera extensión SIP.

# 21. Configuración de AMI (Asterisk Manager Interface)

**Estado: completado y operativo.**

## 21.1. Objetivo

AMI (Asterisk Manager Interface) permite que aplicaciones externas se conecten a Asterisk mediante TCP para administrar y supervisar la central telefónica.

En esta implementación, AMI se utiliza para:

- Consultar información de extensiones y dispositivos.
- Recibir eventos de registro SIP.
- Recibir eventos de inicio y finalización de llamadas.
- Supervisar canales y estados de llamadas.
- Obtener información del sistema Asterisk.
- Permitir que el backend FastAPI procese eventos de telefonía en tiempo real.

## 21.2. Archivo de configuración

Archivo:

```text
/etc/asterisk/manager.conf
```

## 21.3. Configuración general

La configuración activa es:

```ini
[general]
enabled = yes
webenabled = no
port = 5038
bindaddr = 172.19.0.1
```

Descripción:

| Parámetro | Valor | Función |
|---|---|---|
| `enabled` | yes | Habilita AMI. |
| `webenabled` | no | Deshabilita AMI sobre HTTP. |
| `port` | 5038 | Puerto TCP de AMI. |
| `bindaddr` | 172.19.0.1 | Dirección donde escucha AMI. |

AMI utiliza una conexión TCP directa y no el servidor HTTP de Asterisk.

## 21.4. Usuario AMI para FastAPI

Se creó el usuario `fastapi` para permitir que el backend del panel se conecte a Asterisk.

Configuración:

```ini
[fastapi]
secret = [CREDENCIAL_REDACTADA]
deny = 0.0.0.0/0.0.0.0
permit = 172.19.0.2/255.255.255.255
read = system,call,reporting
write = system,call,reporting,originate
```

Descripción de los parámetros:

| Parámetro | Función |
|---|---|
| `secret` | Contraseña de autenticación AMI. |
| `deny` | Deniega el acceso general. |
| `permit` | Autoriza la IP del backend FastAPI. |
| `read` | Define las categorías de eventos e información que puede consultar. |
| `write` | Define las operaciones que puede ejecutar. |

El acceso está restringido a la dirección IP `172.19.0.2`, correspondiente al backend.

### 21.4.1. Permisos de lectura

```ini
read = system,call,reporting
```

Permite recibir información relacionada con:

- Estado general del sistema.
- Canales y llamadas.
- Información de supervisión y reportes.

### 21.4.2. Permisos de escritura

```ini
write = system,call,reporting,originate
```

Permite ejecutar operaciones de administración, llamadas y acciones de origen de llamadas, según los permisos definidos por Asterisk.

**Consideración de seguridad:** estos permisos incluyen operaciones administrativas y de origen de llamadas. Deben mantenerse únicamente si el backend necesita dichas capacidades.

## 21.5. Arquitectura de conexión AMI

```text
┌──────────────────────────────────────┐
│          Ubuntu 26.04                │
│                                      │
│  ┌────────────────────────────────┐  │
│  │         Asterisk 24             │  │
│  │                                │  │
│  │  AMI                           │  │
│  │  172.19.0.1:5038               │  │
│  │                                │  │
│  └───────────────┬────────────────┘  │
│                  │ TCP                │
│                  │                    │
│  ┌───────────────▼────────────────┐  │
│  │      Docker: realtime-api       │  │
│  │                                │  │
│  │  FastAPI                       │  │
│  │  172.19.0.2                    │  │
│  │                                │  │
│  └────────────────────────────────┘  │
│                                      │
└──────────────────────────────────────┘
```

La comunicación se realiza mediante la red Docker compartida por el backend y el host Asterisk.

## 21.6. Verificación de AMI

Se utilizaron los siguientes comandos:

```bash
sudo asterisk -rx "manager show settings"
```

Resultado relevante:

```text
Manager (AMI):             Yes
Web Manager (AMI/HTTP):    No
TCP Bindaddress:           172.19.0.1:5038
TLS Enable:                No
Allow multiple login:      Yes
Debug:                     No
```

Para consultar los usuarios configurados:

```bash
sudo asterisk -rx "manager show users"
```

Resultado:

```text
username
--------
fastapi

1 manager users configured.
```

## 21.7. Depuración AMI

Durante el diagnóstico de eventos se habilitó temporalmente el modo debug:

```bash
sudo asterisk -rx "manager set debug on"
```

Después de las pruebas se deshabilitó:

```bash
sudo asterisk -rx "manager set debug off"
```

Se confirmó que el estado final de debug es `No`.

No se recomienda mantener el modo debug activado permanentemente en producción.

## 21.8. Consideraciones de seguridad AMI

- La contraseña AMI no debe incluirse en documentación pública.
- El usuario AMI debe tener únicamente los permisos necesarios.
- El acceso está restringido a la IP del backend.
- AMI utiliza TCP sin TLS en la configuración actual.
- El puerto 5038 no debe exponerse a redes no confiables.
- La comunicación debe permanecer dentro de la red privada de integración.

---

# 22. Configuración de ARI (Asterisk REST Interface)

**Estado: completado y operativo.**

## 22.1. Objetivo

ARI (Asterisk REST Interface) permite que aplicaciones externas interactúen con Asterisk mediante una API REST y reciban eventos mediante WebSocket.

En este proyecto se utiliza para:

- Consultar canales activos.
- Consultar bridges.
- Obtener información de endpoints.
- Supervisar estados de dispositivos.
- Recibir eventos de canales y llamadas.
- Mantener información actualizada en el panel de administración.

## 22.2. Archivos de configuración

ARI utiliza dos archivos principales:

```text
/etc/asterisk/ari.conf
/etc/asterisk/http.conf
```

`ari.conf` define la habilitación del servicio y los usuarios autorizados.

`http.conf` define el servidor HTTP utilizado para publicar la API REST y WebSocket.

## 22.3. Configuración del servidor HTTP

Archivo:

```text
/etc/asterisk/http.conf
```

Configuración activa:

```ini
[general]
servername=Asterisk
enabled=yes
bindaddr=172.19.0.1
bindport=8088
```

Descripción:

| Parámetro | Valor | Función |
|---|---|---|
| `servername` | Asterisk | Identificación del servidor HTTP. |
| `enabled` | yes | Habilita el servidor HTTP. |
| `bindaddr` | 172.19.0.1 | Dirección de escucha. |
| `bindport` | 8088 | Puerto HTTP. |

El servidor HTTP de Asterisk publica las siguientes rutas:

| Ruta | Función |
|---|---|
| `/ari/` | API REST de Asterisk. |
| `/ws` | WebSocket de Asterisk. |
| `/metrics/` | Métricas. |
| `/media/` | Media sobre WebSocket. |
| `/phoneprov/` | Aprovisionamiento de teléfonos. |

## 22.4. Configuración general de ARI

Archivo:

```text
/etc/asterisk/ari.conf
```

Configuración activa:

```ini
[general]
enabled = yes
```

ARI está habilitado y utiliza el servidor HTTP configurado en `http.conf`.

## 22.5. Usuario ARI para FastAPI

Se configuró el usuario:

```ini
[fastapi_ari]
type = user
read_only = no
password = [CREDENCIAL_REDACTADA]
deny = 0.0.0.0/0
permit = 172.19.0.2/32
```

Descripción:

| Parámetro | Valor | Función |
|---|---|---|
| `type` | user | Define una cuenta ARI. |
| `read_only` | no | Permite operaciones de lectura y escritura. |
| `password` | Redactada | Credencial de autenticación. |
| `deny` | 0.0.0.0/0 | Deniega el acceso general. |
| `permit` | 172.19.0.2/32 | Autoriza al backend FastAPI. |

El usuario `fastapi_ari` tiene permisos de lectura y escritura. Su contraseña es independiente de la credencial AMI y de las credenciales PostgreSQL.

## 22.6. Arquitectura de conexión ARI

```text
┌──────────────────────────────────────┐
│          Ubuntu 26.04                │
│                                      │
│  ┌────────────────────────────────┐  │
│  │         Asterisk 24             │  │
│  │                                │  │
│  │  HTTP / ARI                    │  │
│  │  172.19.0.1:8088               │  │
│  │                                │  │
│  │  REST: /ari/                   │  │
│  │  WebSocket: /ws                │  │
│  └───────────────┬────────────────┘  │
│                  │                    │
│             HTTP / WS                 │
│                  │                    │
│  ┌───────────────▼────────────────┐  │
│  │      Docker: realtime-api       │  │
│  │                                │  │
│  │  FastAPI                       │  │
│  │  172.19.0.2                    │  │
│  │                                │  │
│  └────────────────────────────────┘  │
│                                      │
└──────────────────────────────────────┘
```

## 22.7. Verificación del servidor HTTP

Comando:

```bash
sudo asterisk -rx "http show status"
```

Resultado observado:

```text
HTTP Server Status:
Prefix:
Server: Asterisk
Server Enabled and Bound to 172.19.0.1:8088

Enabled URI's:
/phoneprov/... => Asterisk HTTP Phone Provisioning Tool
/metrics/... => Prometheus Metrics URI
/media/... => Media over Websocket
/ari/... => Asterisk RESTful API
/ws => Asterisk HTTP WebSocket

Enabled Redirects:
  None.

Path Restrictions:
  None.
```

## 22.8. Verificación de usuarios ARI

Comando:

```bash
sudo asterisk -rx "ari show users"
```

Resultado:

```text
r/o?  ACL?  Username
----  ----  --------
No    Yes   fastapi_ari
```

Interpretación:

- `r/o? No`: el usuario no es de solo lectura.
- `ACL? Yes`: el usuario tiene restricciones de acceso configuradas.
- Usuario: `fastapi_ari`.

## 22.9. Consideraciones de seguridad ARI

- La contraseña ARI no debe incluirse en documentación pública.
- El acceso está restringido a la IP del backend.
- El puerto 8088 no debe exponerse a redes no confiables.
- La configuración actual utiliza HTTP sin TLS.
- La comunicación debe permanecer en la red privada de integración.
- El usuario tiene permisos de escritura, por lo que sus credenciales deben protegerse.

---

# 23. Integración de AMI y ARI con el panel de administración

**Estado: implementado y operativo.**

## 23.1. Arquitectura

El backend FastAPI del panel se conecta directamente con Asterisk utilizando dos interfaces independientes:

| Interfaz | Protocolo | Puerto | Función |
|---|---|---|---|
| AMI | TCP | 5038 | Eventos y supervisión mediante Manager Interface. |
| ARI | HTTP / WebSocket | 8088 | API REST y eventos en tiempo real. |

## 23.2. Backend

El backend está implementado con FastAPI y se ejecuta en Docker.

Dirección del contenedor:

```text
172.19.0.2
```

Asterisk escucha en:

```text
172.19.0.1
```

## 23.3. Funciones integradas

### AMI

- Monitoreo de registros.
- Recepción de eventos de llamadas.
- Seguimiento de canales.
- Procesamiento del inicio y finalización de llamadas.
- Actualización del historial de llamadas.

### ARI

- Consulta de canales.
- Consulta de bridges.
- Consulta de endpoints.
- Consulta de estados de dispositivos.
- Recepción de eventos WebSocket.

## 23.4. Verificación de integración

Se comprobó que:

- AMI establece conexión TCP.
- AMI autentica correctamente.
- ARI establece conexión WebSocket.
- Los endpoints REST responden correctamente.
- Los eventos SSE del backend están disponibles.
- El panel muestra el estado de conexión de AMI y ARI.

---

# 24. Diagnóstico y mantenimiento de AMI y ARI

## 24.1. Comandos de diagnóstico AMI

Consultar configuración:

```bash
sudo asterisk -rx "manager show settings"
```

Consultar usuarios:

```bash
sudo asterisk -rx "manager show users"
```

Habilitar depuración temporal:

```bash
sudo asterisk -rx "manager set debug on"
```

Deshabilitar depuración:

```bash
sudo asterisk -rx "manager set debug off"
```

Consultar puertos:

```bash
sudo ss -lntp | grep ':5038'
```

## 24.2. Comandos de diagnóstico ARI

Consultar HTTP:

```bash
sudo asterisk -rx "http show status"
```

Consultar usuarios:

```bash
sudo asterisk -rx "ari show users"
```

Consultar puerto:

```bash
sudo ss -lntp | grep ':8088'
```

## 24.3. Verificación de conectividad desde Docker

Consultar conectividad TCP hacia AMI:

```bash
sudo docker compose exec realtime-api \
  python -c "import socket; s=socket.create_connection(('172.19.0.1',5038),5); print('AMI TCP OK'); s.close()"
```

Consultar conectividad TCP hacia HTTP/ARI:

```bash
sudo docker compose exec realtime-api \
  python -c "import socket; s=socket.create_connection(('172.19.0.1',8088),5); print('HTTP/ARI TCP OK'); s.close()"
```

Estas pruebas verifican conectividad TCP, no sustituyen la autenticación AMI ni la autenticación ARI.

## 24.4. Consideraciones de seguridad generales

La arquitectura utiliza una red privada de integración entre el backend y Asterisk.

Las credenciales AMI y ARI deben almacenarse en variables de entorno o archivos protegidos, evitando incluirlas en el código fuente o en documentación compartida.

La configuración actual no habilita TLS para AMI ni HTTPS para ARI. Si las interfaces llegaran a atravesar redes no confiables, se deberá implementar un mecanismo de protección adicional, como TLS o una VPN.

### Verificación de puertos AMI y ARI

Se verificó que Asterisk mantiene abiertos los puertos correspondientes a AMI y al servidor HTTP utilizado por ARI.

**Comando ejecutado:**

```bash
sudo ss -lntp | grep -E ':(5038|8088)\b'
```

**Resultado:**

```text
LISTEN 0 10 172.19.0.1:5038 0.0.0.0:* users:(("asterisk",pid=2001,fd=10))
LISTEN 0 10 172.19.0.1:8088 0.0.0.0:* users:(("asterisk",pid=2001,fd=9))
```

**Interpretación:**

- Puerto TCP `5038`: AMI está escuchando en `172.19.0.1`.
- Puerto TCP `8088`: servidor HTTP de Asterisk, utilizado por ARI, está escuchando en `172.19.0.1`.
- Ambos puertos pertenecen al proceso Asterisk.
- La dirección `172.19.0.1` corresponde a la interfaz del host dentro de la red bridge Docker utilizada por el backend FastAPI.

Esta configuración permite que el contenedor backend (`172.19.0.2`) se comunique con Asterisk a través de la red Docker interna, sin necesidad de publicar estos puertos en todas las interfaces del servidor.

**Estado de la verificación:** ambos puertos están en estado `LISTEN`.
