#!/usr/bin/env bash
# Restaura a rede do r-filial depois de "docker stop" + "docker start".
# Ao parar um contêiner, o Docker apaga o namespace de rede dele: somem as interfaces
# (eth1 e eth2), os IPs e a eth1 do r-matriz (o outro lado do par veth da WAN).
set -u
M=clab-cafeplanalto-r-matriz
F=clab-cafeplanalto-r-filial

if [ "$(docker inspect -f '{{.State.Running}}' $F 2>/dev/null)" != "true" ]; then
  echo "O $F nao esta rodando. Rode primeiro: docker start $F"
  exit 1
fi
sleep 3
PM=$(docker inspect -f '{{.State.Pid}}' $M)
PF=$(docker inspect -f '{{.State.Pid}}' $F)

# 1) enlace WAN: par veth r-matriz:eth1 <-> r-filial:eth1
if ! docker exec $F ip link show eth1 >/dev/null 2>&1; then
  docker exec $M ip link del eth1 2>/dev/null || true
  sudo ip link add wan-m type veth peer name wan-f
  sudo ip link set wan-m netns "$PM" name eth1
  sudo ip link set wan-f netns "$PF" name eth1
  echo "enlace WAN recriado"
fi

# 2) LAN da filial: r-filial:eth2 <-> porta fil1 da bridge br-filial
if ! docker exec $F ip link show eth2 >/dev/null 2>&1; then
  sudo ip link del fil1 2>/dev/null || true
  sudo ip link add fil1 type veth peer name lan-f
  sudo ip link set lan-f netns "$PF" name eth2
  sudo ip link set fil1 master br-filial up
  echo "LAN da filial recriada"
fi

# 3) interfaces no ar e enderecos
docker exec $F ip link set eth1 up
docker exec $F ip link set eth2 up
docker exec $M ip link set eth1 up
docker exec $F ip addr add 10.0.0.2/30 dev eth1 2>/dev/null || true
docker exec $F ip addr add 172.20.20.1/24 dev eth2 2>/dev/null || true
docker exec $M ip addr add 10.0.0.1/30 dev eth1 2>/dev/null || true
docker exec $F sysctl -w net.ipv4.ip_forward=1 >/dev/null 2>&1 || true

# 4) snmpd (sobe por exec no deploy, entao nao volta sozinho)
docker exec $F sh -c 'pidof snmpd >/dev/null || { rm -f /var/run/snmpd.pid; snmpd -C -c /etc/snmp/snmpd.conf -Lf /var/log/snmpd.log -p /var/run/snmpd.pid; }'

# 5) rotas estaticas: o FRR reinstala sozinho; so adiciona se faltarem
sleep 6
docker exec $F ip route | grep -q '172.20.10.0/24' || {
  docker exec $F ip route add 172.20.10.0/24 via 10.0.0.1
  docker exec $F ip route add 172.20.99.0/24 via 10.0.0.1
  echo "rotas do r-filial adicionadas (FRR nao reinstalou)"
}
docker exec $M ip route | grep -q '172.20.20.0/24' || {
  docker exec $M ip route add 172.20.20.0/24 via 10.0.0.2
  echo "rota do r-matriz adicionada (FRR nao reinstalou)"
}

echo "--- rotas do r-filial"; docker exec $F ip route
echo "--- rotas do r-matriz"; docker exec $M ip route | grep -E '10.0.0.0|172.20.20'
echo "--- teste filial -> matriz"
docker exec clab-cafeplanalto-cliente-carga ping -c 2 -W 2 172.20.10.10
