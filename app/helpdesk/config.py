import os

# Nomes logicos das capacidades: a aplicacao pede pelo nome logico e o gateway
# decide qual provedor e modelo fisico respondem.
CLASSIFICATION_CAPABILITY = "classificacao-ticket"
SUGGESTION_CAPABILITY = "sugestao-resposta"
REPORT_CAPABILITY = "relatorio-temas"
EXTRACTION_CAPABILITY = "extracao-pedido"

GATEWAY_URL = os.environ["GATEWAY_URL"]
GATEWAY_API_KEY = os.environ["GATEWAY_API_KEY"]
GATEWAY_TIMEOUT = float(os.environ.get("GATEWAY_TIMEOUT", "30"))

TICKETS_FILE = "/data/tickets.jsonl"
TICKETS_PER_CALL = 150
