import os

from rdflib import Namespace
from dotenv import load_dotenv

load_dotenv()

# Base namespaces (from env).

ILOG_BASE_URI = os.getenv(
    "ILOG_BASE_URI",
    "http://www.ias.uni-stuttgart.de/ilog#"  # safe default
)

def _default_instance_uri(base_uri: str) -> str:
    base = base_uri.rstrip("#/")
    return f"{base}/instance/"

ILOG_INSTANCE_URI = os.getenv(
    "ILOG_INSTANCE_URI",
    _default_instance_uri(ILOG_BASE_URI)
)

def _default_attr_uri(base_uri: str) -> str:
    base = base_uri.rstrip("#/")
    return f"{base}/attr/"

ILOG_ATTR_URI = os.getenv(
    "ILOG_ATTR_URI",
    _default_attr_uri(ILOG_BASE_URI)
)

# rdflib Namespace objects.

ILOG = Namespace(ILOG_BASE_URI)
ILOG_INSTANCE = Namespace(ILOG_INSTANCE_URI)
ILOG_ATTR = Namespace(ILOG_ATTR_URI)
OWL = Namespace("http://www.w3.org/2002/07/owl#")
RDFS = Namespace("http://www.w3.org/2000/01/rdf-schema#")
RDF = Namespace("http://www.w3.org/1999/02/22-rdf-syntax-ns#")
XSD = Namespace("http://www.w3.org/2001/XMLSchema#")

TBOX_NS = ILOG_BASE_URI
ABOX_NS = ILOG_INSTANCE_URI
ATTR_NS = ILOG_ATTR_URI

# Canonical Turtle prefix block.

def turtle_prefixes(base_uri: str | None = None) -> str:
    ilog_uri = base_uri or ILOG_BASE_URI
    return f"""
@prefix ilog: <{ilog_uri}> .
@prefix owl:  <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix rdf:  <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix xsd:  <http://www.w3.org/2001/XMLSchema#> .
"""

TURTLE_PREFIXES = turtle_prefixes()
