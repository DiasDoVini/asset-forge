"""The pipelines of this package, in the order they are used."""
from .assemble import CharacterAssemble
from .finish import CharacterFinish
from .flow import CharacterParts
from .refs import CharacterRef

PIPELINES = [CharacterParts(), CharacterRef(), CharacterAssemble(), CharacterFinish()]
