-- Cria o usuário e o banco do Argus. Executar como superusuário do PostgreSQL:
--   psql -U postgres -v senha='SENHA_DO_APP' -f scripts/criar_banco_postgres.sql
-- O usuário argus_app é dono só do próprio banco (sem privilégios de superusuário).
CREATE ROLE argus_app LOGIN PASSWORD :'senha';
CREATE DATABASE argus OWNER argus_app ENCODING 'UTF8' TEMPLATE template0;
REVOKE ALL ON DATABASE argus FROM PUBLIC;
