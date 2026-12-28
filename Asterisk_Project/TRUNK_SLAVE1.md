# Troncal PJSIP slave1 hacia master

## Configuracion

Este servidor es el slave `slave1` y se registra contra el master en
`10.1.5.3:5060`. La troncal usa exclusivamente la red privada y su
configuracion esta en `pjsip_slave1_trunk.conf`, incluida desde `pjsip.conf`.

La autenticacion del registro usa el usuario `slave1`. La clave se conserva
unicamente en `/etc/asterisk/pjsip_slave1_trunk.conf`; restringe sus permisos
al usuario que ejecuta Asterisk.

## Enrutamiento

- Las extensiones `1XXX` se resuelven localmente en el slave.
- Para llamar a una extension `XXXX` del master, marca `1*XXXX`. El slave
  retira el prefijo `1*` y envia `XXXX` por la troncal.
- Cualquier otra marcacion con al menos dos digitos desde `internal` se envia
  al master por `PJSIP/<numero>@master`.
- Las llamadas entrantes desde el master se identifican por `10.1.5.3` y
  solo pueden marcar extensiones locales `1XXX` en el contexto `from-master`.

## Aplicar y comprobar

Con Asterisk en ejecucion, recarga solo los componentes modificados:

```bash
asterisk -rx 'module reload res_pjsip.so'
asterisk -rx 'dialplan reload'
asterisk -rx 'pjsip show registrations'
asterisk -rx 'pjsip show endpoint master'
asterisk -rx 'pjsip show contacts'
```

El registro `slave1-registration` debe aparecer con estado `Registered`. Si
el master cambia de IP, actualiza `contact`, `match`, `server_uri` y
`client_uri` en `pjsip_slave1_trunk.conf`, y luego recarga `res_pjsip.so`.