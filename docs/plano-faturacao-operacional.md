# Plano de faturação operacional

## Objetivo

O PATAS emite faturas eletrónicas diretamente à Administração Geral Tributária (AGT), segundo o schema 2.0 da faturação eletrónica. O PATAS é o software de faturação: calcula o IVA, numera os documentos a partir de séries autorizadas pela AGT, assina-os e submete-os à AGT, guardando o resultado da validação.

## Âmbito

- Documentos: FT (fatura), FR (fatura-recibo), RG (recibo de uma FT; os RC antigos ficam só para consulta) e NC (nota de crédito sobre FT/FR).
- Fatura associada a um dono e, opcionalmente, a uma consulta do mesmo dono e clínica; donos e animais arquivados não faturam.
- Linhas com código, descrição, tipo (`SERVICE`/`PRODUCT`), unidade, quantidade, preço unitário sem IVA, desconto e código de IVA.
- IVA calculado no PATAS: `NOR` 14 %, `INT` 7 %, `RED` 5 %, `ISE` 0 % com código de isenção (`Mxx`) e menção impressa. O regime da clínica define o código por omissão (`GERAL` → `NOR`; `SIMPLIFICADO` → `M00`; `EXCLUSAO` → `M04`). O líquido de cada linha é truncado (arredondado por excesso nas NC) e o IVA arredonda por excesso ao cêntimo.
- Cliente sem NIF: "Consumidor final", enviado à AGT com NIF `999999999`.
- Instantâneos de emitente e cliente preservados no documento; documentos emitidos nunca mudam nem são eliminados.
- Configuração fiscal por clínica (só administradores): credenciais AGT, regime de IVA, CAE (por omissão `75000`), número do estabelecimento, chave de assinatura emitida pela AGT e séries.
- Modo `AGT_MODE=mock` por omissão: o fluxo completo funciona localmente sem contactar a AGT.

## Fluxo

1. **Rascunho** (`draft`): a receção cria a fatura com linhas; o servidor calcula subtotal, IVA e total. O rascunho pode ser alterado ou descartado com motivo.
2. **Emitir** (`POST /invoices/{id}/issue`): o PATAS reserva atomicamente o próximo número da série aberta (tipo de documento + ano corrente em Luanda), grava `document_number`, data de sistema e CAE, assina o documento (`jwsDocumentSignature`, RS256 com a chave da clínica) e coloca-o na fila (`agt_status: pending`). FT passa a `sent`; FR passa a `paid`.
3. **Fila**: o `agt-worker` (ou `agt-refresh` a pedido) agrupa até 30 documentos por pedido e chama `registarFactura`; guarda o `requestID` (`submitted`).
4. **Validação**: `obterEstado` é consultado periodicamente. Códigos 7 (cedo demais) e 8 (em processamento) voltam a consultar mais tarde; `E98`/HTTP 429 abranda. Falhas temporárias repetem ao fim de 1 min, 5 min, 30 min, 1 h e depois de 6 em 6 h, sem duplicar; `E94`/`E95` param até alguém corrigir as credenciais ou a chave. Cada documento fica `valid` (V) ou `invalid` (I) com `agt_errors`.
5. **Corrigir**: um documento `invalid` gera, por `POST /invoices/{id}/correct`, um novo rascunho com `documentStatus` C e `rejectedDocumentNo` igual ao número rejeitado; depois de corrigido é emitido como qualquer outro.

### Pagamento, crédito e anulação

- **FT → RG**: o recibo liquida o total bruto da FT, é emitido e submetido de imediato e passa a FT a `paid`.
- **NC**: só segue para a AGT depois de decidida a fatura de origem; credita linhas (total ou parcialmente) de uma FT/FR emitida e não anulada, referenciando documento e linha de origem; a quantidade creditada não excede o remanescente.
- **Anulação**: documento emitido passa a `cancelled` com `documentStatus` A e motivo `I` (incorreção) ou `N` (não realizado) e é ressubmetido à AGT. Uma FT com recibos ou NC não anulados não pode ser anulada.

### Séries

- As séries são autorizadas pela AGT: `solicitarSerie` pede uma nova série (tipo de documento, ano, estabelecimento, indicador de contingência) e `listarSeries` sincroniza as existentes.
- É necessária uma série aberta por tipo (FT, FR, NC, RG) e por ano; até 15 de dezembro só se pede o ano corrente, depois também o seguinte.
- O PATAS nunca inventa séries nem números; a emissão falha com `409` sem série disponível.

## Segurança

- Palavra-passe AGT e chave privada da clínica cifradas em repouso (Fernet, `FISCAL_KEY_ENCRYPTION_KEY`); nunca devolvidas pela API, registadas em logs ou auditoria.
- Chave privada do produtor do software (`jwsSoftwareSignature`) lida de ficheiro montado só no backend e no `agt-worker`.
- Todas as operações são isoladas por `clinic_id` e auditadas.

## Fora do âmbito imediato

- Faturação em contingência (séries com indicador C e regularização posterior): estrutura prevista, fluxo pendente.
- Retenções na fonte (`withholdingTaxList`), moeda estrangeira e pagamentos parciais de FT.
- `listarFacturas` para auditoria.

## Certificação e pendentes AGT

O schema 1 deixou de ser suportado em 1 de setembro de 2026. O PATAS usa o schema 2.0 e precisa da sua própria certificação: registo do produtor no Portal do Parceiro de homologação, execução dos cenários de teste de cada API, NIF ativo, representante legal e certidão de conformidade tributária válida.

Falta obter da AGT ou do contabilista:

- `softwareValidationNumber` e URL de produção (hoje só a homologação `https://sifphml.minfin.gov.ao/sigt/fe/v1`).
- Tratamento de IVA dos serviços veterinários: a isenção `M22` refere-se a serviços médico-sanitários humanos e não deve ser assumida por omissão.

Perguntas em aberto à AGT. Entre parênteses está a configuração a mudar depois de uma resposta escrita:

1. `signatureVersion` continua a existir no schema 2.0 e com que valor? (`AGT_SIGNATURE_VERSION`, `AGT_SERIES_OMIT_SIGNATURE_VERSION`)
2. O cabeçalho JWS leva `typ` `JWT` ou `JOSE`? (`AGT_JWS_HEADER_TYP`)
3. `jwsSoftwareSignature` assina todo o `softwareInfoDetail` ou só os três campos base, e é igual em `solicitarSerie`? (`AGT_SOFTWARE_SIGNATURE_SCOPE`)
4. `solicitarSerie` assina `seriesContingencyIndicator`? (`AGT_SERIES_SIGNATURE_INCLUDES_CONTINGENCY`)
5. `consultarFactura` recebe `invoiceNo` ou `documentNo`, e qual é a forma real da resposta? (`AGT_QUERY_DOCUMENT_PARAMETER`)
6. `companyName` é o nome do cliente ou do emitente? (`AGT_COMPANY_NAME_SOURCE`)
7. Os códigos de `operationType` são `SG` para serviços e `TB` para bens?
8. Como se anula um documento: `documentStatus` A em `registarFactura` ou o serviço `anularFactura`, cujo payload não está publicado?
9. Numa NC parcial, o IVA pode ficar um cêntimo abaixo do arredondamento por excesso, para a soma das NC fechar com a fatura?
10. `referenceItemLineNo` existe no schema 2.0?
11. Num duplicado (E09), `successRequestID` é um só por resposta? Pode repetir-se o mesmo `submissionUUID` depois de um timeout?
12. Que valores de `resultCode` devolve `solicitarSerie` e o que significa E49?
13. As séries do ano seguinte abrem a 15 ou a 16 de dezembro?
14. O campo dos recibos escreve-se `OriginatingON`? Os valores têm duas casas decimais, apesar da referência a dez?
15. Que versão de QR é aceite, se o endereço oficial de consulta não cabe na versão 4-M (62 bytes)? O logótipo da AGT ao centro é obrigatório?

Até haver resposta à pergunta 8, não usar a anulação contra a AGT real; corrigir com nota de crédito.

## Testes e gate de entrega

- Backend: cálculo de IVA e arredondamento, regimes e isenções, numeração atómica, assinatura, emissão FT/FR, RG, NC, anulação, correção, fila e polling AGT em modo mock, isolamento por clínica e permissões `fiscal:manage`.
- Migração: base vazia e atualização com faturas anteriores (`python scripts/test_migrations.py`).
- Frontend: rascunho com IVA, emissão, estado AGT, recibo, nota de crédito, anulação, correção e configuração fiscal.
- Homologação AGT: emitir, validar e anular cada tipo de documento antes de usar `AGT_MODE=agt` com dados reais.

## Definição de concluído

- Uma rececionista prepara e emite FT/FR com IVA calculado pelo PATAS, sem digitar totais.
- Cada documento emitido tem número de série AGT, assinatura e estado de validação AGT visíveis.
- Pagamentos, créditos e anulações geram documentos próprios; nada emitido é alterado ou eliminado.
- Documentos inválidos podem ser corrigidos pelo fluxo de correção.
