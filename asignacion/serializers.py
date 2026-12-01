"""Representación de solicitud para asignación de costurera."""

from rest_framework import serializers


class AsignarCostureraSerializer(serializers.Serializer):
    costurera = serializers.IntegerField(min_value=1)


class CostureraDisponibleSerializer(serializers.Serializer):
    """Solo id y nombre: la recepción no necesita correo ni otros datos."""

    id = serializers.IntegerField()
    nombre = serializers.CharField()


class AsignacionResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    codigo = serializers.CharField()
    costurera = serializers.IntegerField()
    costurera_nombre = serializers.CharField()
