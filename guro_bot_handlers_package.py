import guro_bot_handlers_admin as admin
import guro_bot_handlers_assets as assets
import guro_bot_handlers_auction as auction
import guro_bot_handlers_bank as bank
import guro_bot_handlers_cars as cars
import guro_bot_handlers_energy as energy
import guro_bot_handlers_estate as estate
import guro_bot_handlers_events as events
import guro_bot_handlers_museum as museum
import guro_bot_handlers_reputation as reputation
import guro_bot_handlers_travel as travel
import guro_bot_handlers_business as business
import guro_bot_handlers_cities as cities
import guro_bot_handlers_corps as corps
import guro_bot_handlers_premium as premium
import guro_bot_handlers_progress as progress
import guro_bot_handlers_daily as daily
import guro_bot_handlers_inventory as inventory
import guro_bot_handlers_mine as mine
import guro_bot_handlers_profile as profile
import guro_bot_handlers_start as start
import guro_bot_handlers_stats as stats
import guro_bot_handlers_transfers as transfers


def all_routers():
    # admin первым: его команды не должны перехватываться остальными
    return [admin.router, start.router, profile.router, mine.router, business.router,
            cities.router, bank.router, inventory.router, daily.router, stats.router, transfers.router, auction.router, cars.router, assets.router, energy.router, events.router, reputation.router, travel.router, corps.router, premium.router, progress.router, estate.router, museum.router]
