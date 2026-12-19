import itertools

import pytest

from app.core.errors import ForbiddenError, InvalidStatusTransitionError
from app.models import OrderStatus, Role
from app.services.order_status_service import TRANSITIONS, Actor, validate_transition

ACTORS = {r: Actor(role=r, user_id=1, canteen_id=1) for r in Role}


@pytest.mark.parametrize("current,new", list(itertools.product(OrderStatus, OrderStatus)))
def test_every_pair_matches_the_table(current, new):
    allowed_roles = TRANSITIONS.get((current, new))
    for role, actor in ACTORS.items():
        if allowed_roles is None:
            with pytest.raises(InvalidStatusTransitionError):
                validate_transition(current, new, actor)
        elif role in allowed_roles:
            validate_transition(current, new, actor)
        else:
            with pytest.raises(ForbiddenError):
                validate_transition(current, new, actor)


def test_terminal_states_have_no_exits():
    terminal = {OrderStatus.COMPLETED, OrderStatus.CANCELLED, OrderStatus.EXPIRED, OrderStatus.REJECTED}
    assert not [pair for pair in TRANSITIONS if pair[0] in terminal]
