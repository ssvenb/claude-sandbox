"""SVC-89: the ops of this service, their names and arguments, are what its contract (src/services/credentials/host/contract.py) says, by which CI tells a change that concerns
whoever is built on the service from one that is the service's own."""
from support.contracts import of_the_service


def test_SVC_89_the_service_has_the_ops_that_its_contract_says():
    has, said = of_the_service("credentials")
    assert has == said and said
