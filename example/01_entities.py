"""01 - Live objects (entities) as agent tools.

``ToToolManager`` exposes the public methods of live Python objects as
pydantic-ai tools. The tool calls mutate the same object you hold in your
code: no serialization, no copying, no dependency container.

Run from the repository root::

    python example/01_entities.py
"""

from __future__ import annotations

import asyncio

from _support import banner, resolve_model
from pydantic_ai import Agent

from to_tool_manager import Entity, ToToolManager


class Carro:
    def __init__(self, marca: str, combustible: int = 100) -> None:
        self.marca = marca
        self.combustible = combustible
        self.km = 0

    def avanzar(self, distancia: int) -> str:
        """Avanza el carro una distancia en kilómetros y consume combustible."""
        consumo = distancia // 10
        if self.combustible < consumo:
            return f"No hay suficiente combustible ({self.combustible}%)."
        self.km += distancia
        self.combustible -= consumo
        return f"{self.marca} recorrió {distancia} km. Total: {self.km} km"

    def recargar(self, cantidad: int) -> str:
        """Recarga el tanque de combustible del carro."""
        self.combustible = min(100, self.combustible + cantidad)
        return f"Combustible recargado al {self.combustible}%."


async def main() -> None:
    carro = Carro("Toyota", 80)

    banner("Agent with a live object")
    ttm = ToToolManager(
        entities=[carro],
        instructions="Eres el asistente de viajes del carro.",
    )
    agent = Agent(
        resolve_model(
            [
                ("avanzar", {"distancia": 60}),
                ("recargar", {"cantidad": 15}),
            ]
        ),
        capabilities=[ttm],
    )
    result = await agent.run("Avanza 60 km y luego recarga 15%.")
    print("output:", result.output)
    print("live state:", carro.km, "km,", carro.combustible, "% de combustible")

    banner("Restrict and prefix tool names")
    # ``Entity`` gives explicit control: only ``avanzar`` is exposed and the
    # tool name is prefixed with the lowercase class name -> ``carro_avanzar``.
    solo_avanzar = ToToolManager(entities=[Entity(entity=carro, include=["avanzar"])], prefix=True)
    print("exposed tools:", solo_avanzar.tool_names)


if __name__ == "__main__":
    asyncio.run(main())
