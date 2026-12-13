ARG BUILD_FROM
FROM ${BUILD_FROM}

RUN apk add --no-cache bluez dbus

WORKDIR /app
COPY requirements.txt /app/
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY app/ /app/
COPY run.sh /run.sh
RUN chmod a+x /run.sh

CMD [ "/run.sh" ]
