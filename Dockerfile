FROM python:3.13-bookworm

WORKDIR /usr/app

COPY ./inventory-service/pyproject.toml /usr/app/inventory-service/
COPY ./inventory-service/inventory_order_service.py /usr/app/inventory-service/

RUN apt-get update && apt-get install -y --no-install-recommends wget ca-certificates \
 && ARCH=$(dpkg --print-architecture) \
 && wget -q -O /usr/app/gg.deb "https://github.com/grft-dev/graftcode-gateway/releases/latest/download/gg_linux_${ARCH}.deb" \
 && dpkg -i /usr/app/gg.deb \
 && rm -f /usr/app/gg.deb \
 && apt-get clean \
 && rm -rf /var/lib/apt/lists/*

ENV INVENTORY_DB_PATH=/usr/app/data/inventory.db

EXPOSE 80
EXPOSE 81

CMD ["gg", "--runtime", "python", "--modules", "./inventory-service/"]
