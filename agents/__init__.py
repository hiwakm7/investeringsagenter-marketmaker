from .agent_00_projektledare import Agent00Projektledare
from .agent_01_riskmanager import Agent01Riskmanager
from .agent_02_datainsamlare import Agent02Datainsamlare
from .agent_03_analytiker import Agent03Analytiker
from .agent_04_drift import Agent04Drift
from .agent_05_strategi import Agent05Strategi
from .agent_06_veckorapport import Agent06Veckorapport

AGENTS = {
    "00": Agent00Projektledare,
    "01": Agent01Riskmanager,
    "02": Agent02Datainsamlare,
    "03": Agent03Analytiker,
    "04": Agent04Drift,
    "05": Agent05Strategi,
    "06": Agent06Veckorapport,
}
