import os

# Nomes logicos das capacidades: a aplicacao pede pelo nome logico e o gateway
# decide qual provedor e modelo fisico respondem.
CLASSIFICATION_CAPABILITY = "classificacao-ticket"
SUGGESTION_CAPABILITY = "sugestao-resposta"
REPORT_CAPABILITY = "relatorio-temas"
EXTRACTION_CAPABILITY = "extracao-pedido"

GATEWAY_URL = os.environ["GATEWAY_URL"]
GATEWAY_API_KEY = os.environ["GATEWAY_API_KEY"]

# Orcamento de latencia por capacidade, do lado da aplicacao (segundos). E o limite
# externo, maior que o pior caso de sucesso do gateway para a mesma capacidade: o
# gateway faz no maximo 2 tentativas por destino antes de entregar o resultado. Com o
# gateway fora (ou travado), a feature corta aqui e responde erro explicito, em vez de
# ficar pendurada ate a borda devolver 504.
TIMEOUT_CLASSIFICACAO = float(os.environ.get("TIMEOUT_CLASSIFICACAO", "12"))
TIMEOUT_EXTRACAO = float(os.environ.get("TIMEOUT_EXTRACAO", "12"))
TIMEOUT_SUGESTAO = float(os.environ.get("TIMEOUT_SUGESTAO", "20"))
TIMEOUT_RELATORIO = float(os.environ.get("TIMEOUT_RELATORIO", "20"))

TIMEOUTS = {
    CLASSIFICATION_CAPABILITY: TIMEOUT_CLASSIFICACAO,
    SUGGESTION_CAPABILITY: TIMEOUT_SUGESTAO,
    REPORT_CAPABILITY: TIMEOUT_RELATORIO,
    EXTRACTION_CAPABILITY: TIMEOUT_EXTRACAO,
}

TICKETS_FILE = "/data/tickets.jsonl"
TICKETS_PER_CALL = 150
