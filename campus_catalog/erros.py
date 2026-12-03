"""Falhas de leitura que a API traduz em 503."""


class DependenciaIndisponivel(Exception):
    """O adaptador de leitura falhou ou não respondeu dentro do prazo."""


class HistoricoIndisponivel(Exception):
    """O adaptador não tem o histórico do objeto, por falha ou por falta de capacidade."""


class DadosInvalidos(Exception):
    """O adaptador devolveu um objeto que não pode ser representado corretamente."""
