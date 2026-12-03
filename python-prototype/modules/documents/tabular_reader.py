import pandas as pd

def read_table(file, suffix):
    if suffix == "csv":
        return pd.read_csv(file)
    if suffix == "xlsx":
        return pd.read_excel(file)
    raise ValueError(f"Неподдерживаемый табличный формат: {suffix}")
