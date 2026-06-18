import ollama

from app.config import settings


def model_name(model: object) -> str:
    if isinstance(model, dict):
        return str(model.get("name") or model.get("model") or "")
    return str(getattr(model, "name", None) or getattr(model, "model", ""))


def main() -> None:
    client = ollama.Client(host=settings.ollama_base_url, timeout=120)
    print(f"Testando Ollama em: {settings.ollama_base_url}")
    print(f"Modelo configurado: {settings.ollama_model}")

    models = client.list()
    model_items = models.get("models", []) if isinstance(models, dict) else getattr(models, "models", [])
    names = [name for name in (model_name(model) for model in model_items) if name]
    if names:
        print("Modelos disponiveis:")
        for name in names:
            print(f"- {name}")
    else:
        print("Conectou, mas nenhum modelo foi listado.")

    if settings.ollama_model not in names:
        print(f"Aviso: modelo {settings.ollama_model} nao apareceu na lista.")

    print("Gerando resposta curta de teste...")
    response = client.generate(
        model=settings.ollama_model,
        prompt="Responda apenas: conexao ok",
        options={"num_predict": 12},
    )
    print("Resposta do modelo:")
    print(response["response"])


if __name__ == "__main__":
    main()
