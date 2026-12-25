# Агент вилучення даних з технічної документації

## Встановлення (Windows, Python 3.13)
```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Налаштування
Створіть у корені файл `.env`:
```
PROVIDER=gemini
GEMINI_API_KEY=ваш_ключ
GEMINI_MODEL=gemini-3.5-flash-lite
```

## Запуск
```
streamlit run app.py
```

## Тести
```
python -m unittest tests.test_core -v
```