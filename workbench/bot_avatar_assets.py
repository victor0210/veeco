"""Built-in Bot avatar shapes and their public static asset paths."""

CLOSEUP_SHAPES = (
    "closeup-rabbit", "closeup-calico", "closeup-otter", "closeup-penguin",
    "closeup-whale", "closeup-octopus", "closeup-peach", "closeup-fan",
    "closeup-teapot", "closeup-envelope", "closeup-bulb", "closeup-cloud",
    "closeup-redpanda", "closeup-chick", "closeup-radio", "closeup-puffer",
    "closeup-mushroom", "closeup-elephant", "closeup-sprout", "closeup-moon",
)

CLOSEUP_ASSET_PATHS = frozenset(
    f"/icons/bot-avatars/{shape}{suffix}.webp"
    for shape in CLOSEUP_SHAPES
    for suffix in ("", "-motion")
)
