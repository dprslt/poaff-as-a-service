#!/usr/bin/env python3
"""Layout A output variants: AIP-only and ZSM-only main global files."""

cstVariantAip:str       = "aip"
cstVariantZsm:str       = "zsm"
cstLayoutVariants:tuple = (cstVariantAip, cstVariantZsm)
cstZsmSrcKey:str        = "ZSM"


def isAreaInVariant(oGlobalCat:dict, sVariant:str=None) -> bool:
    """Return True when a consolidated area belongs in the requested variant."""
    if not sVariant:
        return True
    bIsZsm:bool = oGlobalCat.get("keySrcFile", "") == cstZsmSrcKey
    if sVariant == cstVariantZsm:
        return bIsZsm
    if sVariant == cstVariantAip:
        return not bIsZsm
    raise ValueError("Unknown output variant: {0}".format(sVariant))


def applyVariantFileName(sFile:str, sVariant:str=None) -> str:
    """Insert '-<variant>' before the extension of output file *sFile*."""
    if not sVariant:
        return sFile
    iPos:int = sFile.rfind(".")
    if iPos < 0:
        return "{0}-{1}".format(sFile, sVariant)
    return "{0}-{1}{2}".format(sFile[:iPos], sVariant, sFile[iPos:])
