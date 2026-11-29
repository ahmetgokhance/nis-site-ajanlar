"""Yazar: olgu notlarından hedef dilde, ana dili gibi özgün makale yazar."""
from __future__ import annotations

from . import bus
from .core import LLM, Article

SYSTEM = ("Eres un redactor nativo de español, experto y cercano. Escribes artículos originales, "
          "útiles y bien estructurados para lectores hispanohablantes. Nunca inventas datos: "
          "si algo no está en las notas, lo dices de forma general o no lo dices.")


def write(art: Article, cfg: dict, llm: LLM, feedback: str = "") -> Article:
    lim = cfg["limits"]
    prompt = (
        f"Escribe un artículo en Markdown sobre: «{art.title}».\n"
        f"Búsqueda principal: {art.keyword}. Intención: {art.intent}.\n"
        f"Extensión: {lim['min_words']}-{lim['max_words']} palabras.\n"
        "Estructura: introducción breve que responda directamente la pregunta; secciones ## y ###; "
        "pasos numerados o tablas cuando ayuden; una sección de preguntas frecuentes (3-5); conclusión.\n"
        "Adapta al lector hispanohablante (unidades métricas, ejemplos y productos disponibles en España "
        "y Latinoamérica). No menciones que eres una IA. No incluyas el título H1.\n"
        "Marca con [IMAGEN: descripción] 1-2 lugares donde una imagen ayudaría.\n\n"
        "Escribe como una persona nativa: frases de longitud variada, vocabulario concreto, sin fórmulas "
        "como «en el mundo actual», «sumérgete», «es crucial», «en resumen».\n"
        f"{bus.notes_for('writer')}\n"
        f"Notas de investigación (hechos verificados, no copiar literalmente):\n{art.facts}\n"
    )
    if feedback:
        prompt += f"\nEsta es una reescritura. Corrige estos problemas del editor:\n{feedback}\n"
    art.body_md = llm.complete(prompt, SYSTEM, temperature=0.8).strip()
    art.status = "drafted"
    return art
