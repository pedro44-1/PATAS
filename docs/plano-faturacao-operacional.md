# Plano de faturação operacional

## Objetivo

O PATAS emite faturas eletrónicas diretamente à Administração Geral Tributária (AGT), segundo a especificação técnica de faturação eletrónica DS.120 v1.1 (06/11/2025). O PATAS é o software de faturação: calcula o IVA, numera os documentos a partir de séries autorizadas pela AGT, assina-os e submete-os à AGT, guardando o resultado da validação.

## Âmbito

- Documentos: FT (fatura), FR (fatura-recibo), RC (recibo de uma FT) e NC (nota de crédito sobre FT/FR).
- Fatura associada a um dono e, opcionalmente, a uma consulta do mesmo dono e clínica; donos e animais arquivados não faturam.
- Linhas com código, descrição, tipo (`SERVICE`/`PRODUCT`), unidade, quantidade, preço unitário sem IVA, desconto e código de IVA.
- IVA calculado no PATAS: `NOR` 14 %, `INT` 7 %, `RED` 5 %, `ISE` 0 % com código de isenção (`Mxx`) e menção impressa. O regime da clínica define o código por omissão (`GERAL` → `NOR`; `SIMPLIFICADO` → `M00`; `EXCLUSAO` → `M04`). O IVA de cada linha arredonda por excesso ao cêntimo.
- Cliente sem NIF: "Consumidor final", enviado à AGT com NIF `999999999`.
- Instantâneos de emitente e cliente preservados no documento; documentos emitidos nunca mudam nem são eliminados.
- Configuração fiscal por clínica (só administradores): credenciais AGT, regime de IVA, CAE (por omissão `75000`), número do estabelecimento, par de chaves RSA e séries.
- Modo `AGT_MODE=mock` por omissão: o fluxo completo funciona localmente sem contactar a AGT.

## Fluxo

1. **Rascunho** (`draft`): a receção cria a fatura com linhas; o servidor calcula subtotal, IVA e total. O rascunho pode ser alterado ou descartado com motivo.
2. **Emitir** (`POST /invoices/{id}/issue`): o PATAS reserva atomicamente o próximo número da série aberta (tipo de documento + ano corrente em Luanda), grava `document_number`, data de sistema e CAE, assina o documento (`jwsDocumentSignature`, RS256 com a chave da clínica) e coloca-o na fila (`agt_status: pending`). FT passa a `sent`; FR passa a `paid`.
3. **Fila**: o `agt-worker` (ou `agt-refresh` a pedido) agrupa até 30 documentos por pedido e chama `registarFactura`; guarda o `requestID` (`submitted`).
4. **Validação**: `obterEstado` é consultado periodicamente. Códigos 7 (cedo demais) e 8 (em processamento) voltam a consultar mais tarde; `E98`/HTTP 429 abranda. Cada documento fica `valid` (V) ou `invalid` (I) com `agt_errors`.
5. **Corrigir**: um documento `invalid` gera, por `POST /invoices/{id}/correct`, um novo rascunho com `documentStatus` C e `rejectedDocumentNo` igual ao número rejeitado; depois de corrigido é emitido como qualquer outro.

### Pagamento, crédito e anulação

- **FT → RC**: o recibo liquida o total bruto da FT, é emitido e submetido de imediato e passa a FT a `paid`.
- **NC**: credita linhas (total ou parcialmente) de uma FT/FR emitida e não anulada, referenciando documento e linha de origem; a quantidade creditada não excede o remanescente.
- **Anulação**: documento emitido passa a `cancelled` com `documentStatus` A e motivo `I` (incorreção) ou `N` (não realizado) e é ressubmetido à AGT. Uma FT com RC/NC não anulados não pode ser anulada.

### Séries

- As séries são autorizadas pela AGT: `solicitarSerie` pede uma nova série (tipo de documento, ano, estabelecimento, indicador de contingência) e `listarSeries` sincroniza as existentes.
- É necessária uma série aberta por tipo (FT, FR, NC, RC) e por ano; até 15 de dezembro só se pede o ano corrente, depois também o seguinte.
- O PATAS nunca inventa séries nem números; a emissão falha com `409` sem série disponível.

## Segurança

- Palavra-passe AGT e chave privada da clínica cifradas em repouso (Fernet, `FISCAL_KEY_ENCRYPTION_KEY`); nunca devolvidas pela API, registadas em logs ou auditoria.
- Chave privada do produtor do software (`jwsSoftwareSignature`) lida de ficheiro montado só no backend e no `agt-worker`.
- Todas as operações são isoladas por `clinic_id` e auditadas.

## Fora do âmbito imediato

- Faturação em contingência (séries com indicador C e regularização posterior): estrutura prevista, fluxo pendente.
- Retenções na fonte (`withholdingTaxList`), moeda estrangeira e pagamentos parciais de FT.
- `consultarFactura` e `listarFacturas` para auditoria ou reconciliação.

## Pendentes AGT

- Página de atualização do esquema no `portaldoparceiro.minfin.gov.ao` ainda não revista (protegida por verificação anti-bot).
- Formato exato do payload JWS e campos assinados de `consultarFactura` e `solicitarSerie`/`listarSeries` a confirmar em homologação.
- URL de produção da AGT (hoje só a homologação `https://sifphml.minfin.gov.ao/sigt/fe/v1`).
- Requisitos de QR code e menções obrigatórias no documento impresso.
- `softwareValidationNumber` e chave do produtor atribuídos na certificação do software.
- Confirmação pelo contabilista do tratamento de IVA dos serviços veterinários: a isenção `M22` refere-se a serviços médico-sanitários humanos e não deve ser assumida por omissão.

## Testes e gate de entrega

- Backend: cálculo de IVA e arredondamento, regimes e isenções, numeração atómica, assinatura, emissão FT/FR, RC, NC, anulação, correção, fila e polling AGT em modo mock, isolamento por clínica e permissões `fiscal:manage`.
- Migração: base vazia e atualização com faturas anteriores (`python scripts/test_migrations.py`).
- Frontend: rascunho com IVA, emissão, estado AGT, recibo, nota de crédito, anulação, correção e configuração fiscal.
- Homologação AGT: emitir, validar e anular cada tipo de documento antes de usar `AGT_MODE=agt` com dados reais.

## Definição de concluído

- Uma rececionista prepara e emite FT/FR com IVA calculado pelo PATAS, sem digitar totais.
- Cada documento emitido tem número de série AGT, assinatura e estado de validação AGT visíveis.
- Pagamentos, créditos e anulações geram documentos próprios; nada emitido é alterado ou eliminado.
- Documentos inválidos podem ser corrigidos pelo fluxo de correção.
