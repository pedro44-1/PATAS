# Operação do piloto LAN

## Âmbito

O piloto corre num único servidor Docker Compose, numa rede privada, apenas em HTTP/80. PostgreSQL e Redis não são publicados pela configuração `infra/docker-compose.yml`; o browser usa o mesmo host para a SPA e `/api/v1`.

## Instalação limpa

No servidor Linux, a partir da raiz do repositório:

```sh
cp infra/.env.example infra/.env
python -c "import secrets; print(secrets.token_urlsafe(64))"
docker compose -f infra/docker-compose.yml --env-file infra/.env config --quiet
docker compose -f infra/docker-compose.yml --env-file infra/.env up -d --build
curl --fail http://127.0.0.1/health
```

Antes de iniciar, substitua em `infra/.env` `POSTGRES_PASSWORD`, `SECRET_KEY` e `ENCRYPTION_KEY`. Restrinja a porta 80 à LAN no firewall do servidor. O serviço `migrate` executa `alembic upgrade head`; o backend só arranca quando a migração termina com sucesso.

Aceda por `http://<ip-do-servidor>/`. O primeiro registo cria uma clínica e o administrador inicial. Contas adicionais são criadas pelo administrador com palavra-passe temporária e ficam limitadas à alteração obrigatória dessa palavra-passe.

## Atualização

1. Anuncie uma janela de manutenção e confirme que não há consultas em edição.
2. Crie e valide um backup.
3. Atualize o código/imagens.
4. Execute `docker compose -f infra/docker-compose.yml --env-file infra/.env up -d --build`.
5. Confirme `docker compose ... ps`, os logs de `migrate` e `curl --fail http://127.0.0.1/health`.
6. Faça login e valide agenda, sala de espera, histórico e faturação no modo configurado.

Se `migrate` falhar, o backend não arranca. Preserve a base, recolha `docker compose -f infra/docker-compose.yml --env-file infra/.env logs migrate` e corrija a causa antes de repetir; não contorne a migração.

## Backup

Crie um dump PostgreSQL em formato customizado:

```sh
sh infra/scripts/backup-db.sh
```

O caminho do ficheiro é devolvido no fim. Pode indicar um diretório externo como primeiro argumento. Guarde cópias fora do servidor, cifradas e com acesso restrito. Um backup só é aceite para dados reais depois de se confirmar que o ficheiro é não vazio e de concluir um ensaio de restauro.

## Restauro e ensaio obrigatório

O restauro substitui os dados atuais. Faça-o numa janela de manutenção e, para o ensaio, prefira uma instalação descartável com uma cópia do `.env` própria:

```sh
CONFIRM_RESTORE=YES sh infra/scripts/restore-db.sh /caminho/patas-AAAAMMDDTHHMMSSZ.dump
curl --fail http://127.0.0.1/health
```

Depois do restauro, confirme que um administrador inicia sessão, que donos/animais arquivados permanecem no histórico, que uma fatura e uma consulta histórica abrem e que uma nova marcação pode ser criada. Registe data, operador, ficheiro, resultado e duração do ensaio fora do repositório.

## Verificações operacionais

- `/health` deve devolver `200` e `database=ok`, `redis=ok`; `503` significa que o nó não está saudável.
- O relógio funcional é `Africa/Luanda`; a persistência usa UTC.
- Donos e animais são arquivados, não apagados. Tratamentos não têm eliminação física. Faturas terminam em `paid` ou `cancelled`; documentos emitidos nunca são eliminados e corrigem-se por anulação (código e motivo), nota de crédito ou correção.
- O piloto não inclui HTTPS público, pagamentos reais, email de convite/recuperação, alta disponibilidade ou monitorização avançada.

## Faturação eletrónica AGT

Por omissão `AGT_MODE=mock`: os documentos são numerados, assinados e "validados" localmente, sem contacto com a AGT. Para ligar à AGT (primeiro em homologação):

1. **Chave de cifra**: gere `FISCAL_KEY_ENCRYPTION_KEY` com `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` e guarde-a em `infra/.env` e numa cópia segura fora do servidor. Perdê-la torna ilegíveis as credenciais e chaves fiscais guardadas.
2. **Chave do produtor**: coloque a chave privada do software (atribuída na certificação) num ficheiro fora do repositório, com acesso restrito, e indique o caminho em `AGT_SOFTWARE_PRIVATE_KEY_FILE`; o Compose monta-o só de leitura no backend e no `agt-worker`. Preencha `AGT_SOFTWARE_VALIDATION_NUMBER`, `AGT_SOFTWARE_PRODUCT_ID` e `AGT_SOFTWARE_PRODUCT_VERSION`.
3. **Ambiente**: use uma base de dados sem documentos emitidos em modo mock. Defina `AGT_SCHEMA_VERSION=2.0` (uma configuração antiga com `1.0` impede o arranque), `AGT_MODE=agt`, `AGT_BASE_URL` (homologação `https://sifphml.minfin.gov.ao/sigt/fe/v1`; produção a confirmar) e `AGT_WORKER_ENABLED=true`. Reinicie com `docker compose -f infra/docker-compose.yml --env-file infra/.env up -d` e confirme `/health` e os logs de `agt-worker`.
4. **Dados da clínica**: em Configurações, um administrador confirma o NIF da clínica e, na secção fiscal, o regime de IVA, o CAE (por omissão `75000`) e o número do estabelecimento (`SEDE` ou o número atribuído pela AGT).
5. **Chaves da clínica**: levante no Portal do Contribuinte a chave privada emitida pela AGT e importe-a em Configurações (`POST /api/v1/fiscal/keys/import`). Uma chave gerada no PATAS só serve para o modo mock.
6. **Credenciais AGT**: introduza o utilizador e a palavra-passe de faturação eletrónica da clínica e ative a configuração fiscal. A palavra-passe fica cifrada e não volta a ser mostrada.
7. **Séries**: sincronize as séries existentes e peça uma série aberta para cada tipo de documento (FT, FR, NC, RG) do ano corrente. A partir de 15 de dezembro, peça também as do ano seguinte.
8. **Ensaio**: emita uma FT, um RG, uma FR, uma NC e uma anulação de teste; confirme que cada documento passa a `valid` e que um documento `invalid` mostra os erros AGT e pode ser corrigido.

O `agt-worker` (`python scripts/agt_worker.py`) submete os documentos pendentes e consulta o estado a cada `AGT_POLL_INTERVAL_SECONDS`; com `AGT_WORKER_ENABLED=false` fica inativo e a submissão faz-se a pedido ("Atualizar estado AGT"). Documentos que fiquem `pending` ou `submitted` durante muito tempo indicam falha de comunicação ou credenciais: verifique os logs do worker. Nunca coloque credenciais AGT, `FISCAL_KEY_ENCRYPTION_KEY` ou chaves privadas no frontend, na documentação ou em logs, e inclua-as no plano de backup seguro. Antes de dados reais, resolva os pendentes listados em `plano-faturacao-operacional.md`.
