from decimal import Decimal

ANONYMOUS_CUSTOMER_TAX_ID = "999999999"
MAX_DOCUMENTS_PER_REQUEST = 30
DEFAULT_EAC_CODE = "75000"
OPERATION_TYPES = {"SERVICE": "SG", "PRODUCT": "TB"}

VAT_RATES: dict[str, Decimal] = {
    "NOR": Decimal(14),
    "INT": Decimal(7),
    "RED": Decimal(5),
    "ISE": Decimal(0),
}

REGIME_EXEMPTION_CODES = {
    "SIMPLIFICADO": "M00",
    "EXCLUSAO": "M04",
}

VAT_EXEMPTIONS: dict[str, str] = {
    "M00": "IVA - Regime Simplificado",
    "M02": "Transmissão de bens e serviço não sujeita",
    "M04": "IVA - Regime de Exclusão",
    "M10": "Isento nos termos da alínea a) do nº1 do artigo 12.º do CIVA",
    "M11": "Isento nos termos da alínea b) do nº1 do artigo 12.º do CIVA",
    "M12": "Isento nos termos da alínea c) do nº1 do artigo 12.º do CIVA",
    "M13": "Isento nos termos da alínea d) do nº1 do artigo 12.º do CIVA",
    "M14": "Isento nos termos da alínea e) do nº1 do artigo 12.º do CIVA",
    "M15": "Isento nos termos da alínea f) do nº1 do artigo 12.º do CIVA",
    "M16": "Isento nos termos da alínea g) do nº1 do artigo 12.º do CIVA",
    "M17": "Isento nos termos da alínea h) do nº1 do artigo 12.º do CIVA",
    "M18": "Isento nos termos da alínea i) do nº1 do artigo 12.º do CIVA",
    "M19": "Isento nos termos da alínea j) do nº1 do artigo 12.º do CIVA",
    "M20": "Isento nos termos da alínea k) do nº1 do artigo 12.º do CIVA",
    "M21": "Isento nos termos da alínea l) do nº1 do artigo 12.º do CIVA",
    "M22": "Isento nos termos da alínea m) do nº1 do artigo 12.º do CIVA",
    "M23": "Isento nos termos da alínea n) do nº1 do artigo 12.º do CIVA",
    "M24": "Isento nos termos da alínea o) do nº1 do artigo 12.º do CIVA",
    "M30": "Isento nos termos da alínea a) do artigo 15.º do CIVA",
    "M31": "Isento nos termos da alínea b) do artigo 15.º do CIVA",
    "M32": "Isento nos termos da alínea c) do artigo 15.º do CIVA",
    "M33": "Isento nos termos da alínea d) do artigo 15.º do CIVA",
    "M34": "Isento nos termos da alínea e) do artigo 15.º do CIVA",
    "M35": "Isento nos termos da alínea f) do artigo 15.º do CIVA",
    "M36": "Isento nos termos da alínea g) do artigo 15.º do CIVA",
    "M37": "Isento nos termos da alínea h) do artigo 15.º do CIVA",
    "M38": "Isento nos termos da alínea i) do artigo 15.º do CIVA",
    "M80": "Isento nos termos da alínea a) do nº1 do artigo 14.º do CIVA",
    "M81": "Isento nos termos da alínea b) do nº1 do artigo 14.º do CIVA",
    "M82": "Isento nos termos da alínea c) do nº1 do artigo 14.º do CIVA",
    "M83": "Isento nos termos da alínea d) do nº1 do artigo 14.º do CIVA",
    "M84": "Isento nos termos da alínea e) do nº1 do artigo 14.º do CIVA",
    "M85": "Isento nos termos da alínea a) do nº2 do artigo 14.º do CIVA",
    "M86": "Isento nos termos da alínea b) do nº2 do artigo 14.º do CIVA",
    "M90": "Isento nos termos da alínea a) do nº1 do artigo 16.º do CIVA",
    "M91": "Isento nos termos da alínea b) do nº1 do artigo 16.º do CIVA",
    "M92": "Isento nos termos da alínea c) do nº1 do artigo 16.º do CIVA",
    "M93": "Isento nos termos da alínea d) do nº1 do artigo 16.º do CIVA",
}

AGT_RESULT_DONE_ALL_VALID = "0"
AGT_RESULT_DONE_MIXED = "1"
AGT_RESULT_DONE_NONE_VALID = "2"
AGT_RESULT_TOO_EARLY = "7"
AGT_RESULT_IN_PROGRESS = "8"
AGT_RESULT_CANCELLED = "9"
AGT_RESULT_FINAL = {AGT_RESULT_DONE_ALL_VALID, AGT_RESULT_DONE_MIXED, AGT_RESULT_DONE_NONE_VALID, AGT_RESULT_CANCELLED}

AGT_ERROR_MESSAGES: dict[str, str] = {
    "E05": "O NIF do emissor não tem actividade registada na AGT",
    "E07": "Software de facturação não certificado",
    "E08": "Assinatura do software não corresponde à informação transmitida",
    "E09": "A factura já consta no repositório da AGT",
    "E10": "Identificação do cliente incorrecta",
    "E11": "NIF angolano desconhecido na AGT",
    "E16": "Numa nota de crédito, a soma a débito tem de ser superior à soma a crédito",
    "E17": "A soma a crédito tem de ser superior à soma a débito",
    "E21": "Valor da linha diferente de quantidade × preço base − desconto",
    "E22": "Total de imposto diferente da soma das linhas",
    "E23": "Total sem imposto diferente da soma das linhas",
    "E24": "Total com imposto diferente da soma das linhas",
    "E28": "O emissor não aderiu à facturação electrónica",
    "E29": "Data do documento anterior à data de adesão",
    "E31": "Código de série já em uso",
    "E33": "Ano da série inválido",
    "E34": "Série inexistente para o contribuinte",
    "E36": "A série foi criada por outro software",
    "E37": "Tipo de documento diferente do da série",
    "E38": "Ano do documento diferente do ano da série",
    "E39": "Assinatura do software não coincide com a certificação",
    "E40": "Assinatura do pedido não coincide com a chamada",
    "E46": "A correcção exige um número de documento novo",
    "E48": "Estabelecimento desconhecido",
    "E93": "Documento desconhecido",
    "E94": "NIF diferente do autenticado",
    "E95": "NIF do emissor diferente do da chamada",
    "E96": "Pedido ainda em processamento",
    "E97": "Consulta prematura",
    "E98": "Demasiadas solicitações repetidas",
}
