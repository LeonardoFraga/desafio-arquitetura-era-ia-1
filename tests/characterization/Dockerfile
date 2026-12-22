FROM python:3.12-slim

WORKDIR /suite
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY test_characterization.py .
COPY cases ./cases

# A opção -o mantém os acentos nos nomes dos casos.
ENTRYPOINT ["pytest", "-vv", "-p", "no:cacheprovider", \
    "-o", "disable_test_id_escaping_and_forfeit_all_rights_to_community_support=true"]
