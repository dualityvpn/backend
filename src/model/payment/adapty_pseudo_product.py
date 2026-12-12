"""Product ids Adapty reports (store "adapty") for access that was given, not bought."""


class AdaptyPseudoProduct:

    # Access levels granted through Adapty's server-side API. Unlike the dashboard ids, this
    # single id covers every access level, so the level is taken from the event's access_level_id.
    SERVER_SIDE = "adapty_server_side_product"
