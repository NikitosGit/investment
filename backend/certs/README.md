# Доверенные сертификаты

## `russian_trusted_root_ca.pem`

Публичный корневой сертификат **Russian Trusted Root CA**. Используется
`MoexClient` как дополнительный якорь доверия поверх `certifi`, потому что
`https://iss.moex.com` отдаёт цепочку `Russian Trusted Root CA` →
`Russian Trusted Sub CA`, которой нет в стандартных хранилищах.

- Источник: официальный сайт Минцифры —
  <https://gu-st.ru/content/lending/russian_trusted_root_ca_pem.crt>
  (PEM-файл, скачан 2026-11-29).
- Субъект: `CN=Russian Trusted Root CA, O=The Ministry of Digital Development
  and Communications, C=RU`.
- Издатель: тот же (самоподписанный корневой сертификат).
- Срок действия: `2022-03-02 04:04` — `2032-02-28 04:04` (UTC).
- Отпечаток SHA-256:
  `D2:6D:2D:02:31:B7:C3:9F:92:CC:73:85:12:BA:54:10:35:19:E4:40:5D:68:B5:BD:70:3E:97:88:CA:8E:CF:31`
  (`d26d2d0231b7c39f92cc738512ba54103519e4405d68b5bd703e9788ca8ecf31`).
- Отпечаток SHA-1:
  `8F:F9:15:CC:AB:7B:C1:6F:8C:5C:80:99:D5:3E:0E:11:5B:3A:EC:2F`.

Здесь хранится только корневой сертификат. Sub CA и приватные ключи в
репозиторий не добавляются: корневого сертификата достаточно, чтобы проверить
всю цепочку MOEX.

### Как используется

`Settings.moex_ca_bundle` по умолчанию указывает на
`certs/russian_trusted_root_ca.pem` (относительно `backend/`). `MoexClient`
строит `ssl.SSLContext` на базе `certifi.where()`, добавляет этот файл через
`load_verify_locations()` и передаёт контекст в `httpx.Client(verify=...)`.
Проверка TLS не отключается. Если файл отсутствует или путь неверен, клиент
пишет warning и продолжает работать с одним `certifi`.

### Как обновить

1. Скачайте актуальный PEM с официального URL выше.
2. Замените `russian_trusted_root_ca.pem`.
3. Сверьте отпечаток SHA-256:

   ```bash
   python -c "import ssl,hashlib; p=open('certs/russian_trusted_root_ca.pem').read(); d=ssl.PEM_cert_to_DER_cert(p); print(hashlib.sha256(d).hexdigest())"
   ```

   или в Windows: `certutil -dump certs/russian_trusted_root_ca.pem`.
4. Обновите отпечаток и дату в этом файле, затем перезапустите приложение.

Не заменяйте проверку TLS на `verify=False` и не добавляйте сюда приватные
ключи.
