from app.views import admin, assets, auth, betting, checkin, donations, health, practice, rhythm, shop, telemetry, titles

routers = [health.router, auth.router, checkin.router, practice.router, shop.router,
           donations.router, admin.router, titles.router, betting.router, assets.router,
           telemetry.router, rhythm.router]
