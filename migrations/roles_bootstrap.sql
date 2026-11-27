-- Aprovisionamiento de roles de PostgreSQL para INVENTARIO_IT.
--
-- Ejecutar como superusuario UNA VEZ sobre una instancia NUEVA o exclusiva
-- (desarrollo, demo o pruebas). No reutiliza ni modifica datos de otros
-- contenedores ni bases de datos, y no contiene credenciales reales.
--
-- Uso (las contrasenas son aleatorias, locales y no se versionan):
--
--   psql -U postgres -d postgres \
--     -v db_name=inventario_it \
--     -v migrador_password="$MIGRADOR_PASSWORD" \
--     -v app_password="$APP_PASSWORD" \
--     -f migrations/roles_bootstrap.sql
--
-- El rol migrador es propietario del esquema y ejecuta Alembic.
-- El rol app no es propietario ni puede ejecutar DDL, DELETE o TRUNCATE.

\set ON_ERROR_STOP on

SELECT format('CREATE ROLE inventario_migrador LOGIN PASSWORD %L', :'migrador_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'inventario_migrador')
\gexec

SELECT format('CREATE ROLE inventario_app LOGIN PASSWORD %L', :'app_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'inventario_app')
\gexec

-- Mantiene las credenciales alineadas con las variables de esta ejecucion.
ALTER ROLE inventario_migrador WITH LOGIN PASSWORD :'migrador_password';
ALTER ROLE inventario_app WITH LOGIN PASSWORD :'app_password';

ALTER DATABASE :"db_name" OWNER TO inventario_migrador;
ALTER SCHEMA public OWNER TO inventario_migrador;

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO inventario_migrador;
GRANT USAGE ON SCHEMA public TO inventario_app;
GRANT CONNECT ON DATABASE :"db_name" TO inventario_app;
