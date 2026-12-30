"""Compatibility exports for the original 2026 entry points.
audit_hash: sha256:14f66e6df953d7062b2f5dc5e39c2283215d3b5238611400d212a5126d9ce104
"""
from .rates import cents as cents
from .rates import schedule as schedule
from .rates import BRACKETS as BRACKETS
from .rates import rates as rates
from .rates import ordinary_tax as ordinary_tax
from .rates import regular as regular
from .rates import niit as niit
from .rates import FTC_EXCEPTION_BRACKET as FTC_EXCEPTION_BRACKET
from .income import business as business
from .income import medicare as medicare
from .income import income as income
from .foreign_tax_credit import tax_events as tax_events
from .foreign_tax_credit import allocation as allocation
from .foreign_tax_credit import BASKETS as BASKETS
from .foreign_tax_credit import POOLS as POOLS
from .foreign_tax_credit import CARRY as CARRY
from .foreign_tax_credit import opening_credits as opening_credits
from .foreign_tax_credit import closing_credits as closing_credits
from .foreign_tax_credit import LIMIT_INPUTS as LIMIT_INPUTS
from .foreign_tax_credit import WORKSHEET as WORKSHEET
from .foreign_tax_credit import DOMESTIC as DOMESTIC
from .foreign_tax_credit import SHARES as SHARES
from .foreign_tax_credit import differential as differential
from .foreign_tax_credit import foreign_bases as foreign_bases
from .foreign_tax_credit import credit as credit
from .amt import amt as amt
from .amt import adjustments as adjustments
from .amt import AMT_LINES as AMT_LINES
from .amt import AMT_ADJUSTMENTS as AMT_ADJUSTMENTS
from .settlement import settlement as settlement
from .settlement import accounts as accounts
