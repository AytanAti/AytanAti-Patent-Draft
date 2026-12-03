
from modules.llm.extraction import extract_synthesis_data


text = """
A solution of 2.5 g of compound A in 50 ml of ethanol
was heated at 80 °C for 4 hours.
After cooling, the product was filtered and dried.
"""

result = extract_synthesis_data(text)

print("Результат извлечения:")
print(result)
