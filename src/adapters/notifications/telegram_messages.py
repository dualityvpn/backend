"""Texts of the customer Telegram bot in en, es, pt and ru (style: docs/TELEGRAM.md)."""
import html
from datetime import datetime
from enum import Enum

from sdk.datetimes import as_utc

DEFAULT_LANGUAGE = "en"
LANGUAGES = ("en", "es", "pt", "ru")


class TelegramNotice(Enum):
    TRAFFIC_SUSPENDED = "traffic_suspended"
    TRAFFIC_SUSPENDED_UNTIL = "traffic_suspended_until"
    # Why a purchase cannot be made (answers to Telegram's pre-checkout query).
    PURCHASE_UNAVAILABLE = "purchase_unavailable"
    PURCHASE_ALREADY_SUBSCRIBED = "purchase_already_subscribed"
    PURCHASE_STARS_SUBSCRIBED = "purchase_stars_subscribed"
    PURCHASE_STARS_CANCELLED = "purchase_stars_cancelled"
    PURCHASE_LIFETIME = "purchase_lifetime"
    PURCHASE_POLICIES = "purchase_policies"
    # The Stars invoice: {plan} is "Basic" / "Premium", {days} the days of one period.
    INVOICE_TITLE = "invoice_title"
    INVOICE_DESCRIPTION = "invoice_description"
    # The one-off invoice of a partner follower's first month: {percent} is the discount.
    INVOICE_DESCRIPTION_DISCOUNTED = "invoice_description_discounted"
    # What the bot itself says (usecases/api/telegram_bot/webhook.py).
    BOT_WELCOME = "bot_welcome"
    BOT_OPEN_APP = "bot_open_app"
    BOT_OPEN_BUTTON = "bot_open_button"
    # A link to the website (chat messages only, never the Mini App).
    BOT_WEBSITE_BUTTON = "bot_website_button"
    # Links to the Terms of Service and the Privacy Policy on the website (the /start greeting only).
    BOT_TOS_BUTTON = "bot_tos_button"
    BOT_PRIVACY_BUTTON = "bot_privacy_button"
    BOT_PAYMENT_GRANTED = "bot_payment_granted"
    # /terms, /support, /paysupport, and the command menu.
    BOT_TERMS = "bot_terms"
    BOT_SUPPORT = "bot_support"
    BOT_PAYSUPPORT = "bot_paysupport"
    COMMAND_START = "command_start"
    COMMAND_TERMS = "command_terms"
    COMMAND_SUPPORT = "command_support"
    COMMAND_PAYSUPPORT = "command_paysupport"
    # The bot's profile (setMyDescription, setMyShortDescription).
    BOT_DESCRIPTION = "bot_description"
    BOT_SHORT_DESCRIPTION = "bot_short_description"
    BOT_PAYMENT_REGISTERED = "bot_payment_registered"
    BOT_PAYMENT_NOT_APPLIED = "bot_payment_not_applied"
    BOT_PAYMENT_PENDING = "bot_payment_pending"
    BOT_PAYMENT_CHECKING = "bot_payment_checking"
    # A payment that cannot be delivered, returned in full.
    BOT_PAYMENT_REFUNDED = "bot_payment_refunded"
    # The approval of an email change asked for an account with a placeholder address.
    EMAIL_CHANGE_APPROVE = "email_change_approve"
    EMAIL_CHANGE_BUTTON = "email_change_button"
    # A partner in the customer bot (usecases/api/telegram_bot/partner.py) and its payouts.
    PARTNER_BOUND = "partner_bound"
    PARTNER_INVITE_INVALID = "partner_invite_invalid"
    PARTNER_OTHER_CAMPAIGN = "partner_other_campaign"
    PARTNER_NOT_BOUND = "partner_not_bound"
    PARTNER_OVERVIEW = "partner_overview"
    PARTNER_NO_WALLET = "partner_no_wallet"
    PARTNER_SET_WALLET = "partner_set_wallet"
    # The saved wallet is a TRC-20 address from the USDT payouts: it is never paid to.
    PARTNER_WALLET_OUTDATED = "partner_wallet_outdated"
    PARTNER_CAN_REQUEST = "partner_can_request"
    PARTNER_BELOW_MINIMUM = "partner_below_minimum"
    PARTNER_REQUEST_OPEN = "partner_request_open"
    PARTNER_WALLET_INVALID = "partner_wallet_invalid"
    PARTNER_WALLET_SET = "partner_wallet_set"
    PARTNER_PAYOUT_REQUESTED = "partner_payout_requested"
    PARTNER_PAYOUT_PAID = "partner_payout_paid"
    PARTNER_PAYOUT_REJECTED = "partner_payout_rejected"
    PARTNER_UNAVAILABLE = "partner_unavailable"
    # A partner who signed up in the customer bot (/start partner), his code and link, the partner commands.
    PARTNER_SIGNED_UP = "partner_signed_up"
    PARTNER_ALREADY = "partner_already"
    PARTNER_SHARE = "partner_share"
    PARTNER_COMMANDS = "partner_commands"
    # The Partner Terms a partner accepts before he gets a code (or later, when a new version is out), the button
    # that accepts them and the answer to it.
    PARTNER_TERMS_FIRST = "partner_terms_first"
    PARTNER_TERMS = "partner_terms"
    PARTNER_TERMS_BUTTON = "partner_terms_button"
    PARTNER_TERMS_ACCEPTED = "partner_terms_accepted"
    # A code a link carried (t.me/<bot>?start=<code>) was entered for the sender's account.
    BOT_CODE_APPLIED = "bot_code_applied"
    # /plans (usecases/api/telegram_bot/plans.py): the plans sold with the payment methods of the catalogue outside
    # Telegram Stars, their prices, and a method that cannot be paid with yet. {method} is the catalogue's label.
    PLANS_CHOOSE = "plans_choose"
    PLANS_EMPTY = "plans_empty"
    PLANS_PRODUCT = "plans_product"
    PLANS_PAY_BUTTON = "plans_pay_button"
    PLANS_METHOD_UNAVAILABLE = "plans_method_unavailable"
    PLANS_PAY_LINK = "plans_pay_link"
    PLANS_BACK_BUTTON = "plans_back_button"
    PLANS_MONTH = "plans_month"
    PLANS_YEAR = "plans_year"
    COMMAND_PLANS = "command_plans"


_TEXTS: dict[TelegramNotice, dict[str, str]] = {
    TelegramNotice.TRAFFIC_SUSPENDED: {
        "en": "You have used all the traffic in your plan. The VPN connection is paused.\n"
              "A subscription has no traffic limit. You can get one in Duality VPN with the button below.",
        "es": "Has usado todo el tráfico de tu plan. La conexión VPN está en pausa.\n"
              "Una suscripción no tiene límite de tráfico. Puedes obtenerla en Duality VPN con el botón de abajo.",
        "pt": "Você usou todo o tráfego do seu plano. A conexão VPN está pausada.\n"
              "A assinatura não tem limite de tráfego. Você pode assinar no Duality VPN pelo botão abaixo.",
        "ru": "Трафик по вашему тарифу израсходован. VPN-подключение приостановлено.\n"
              "У подписки нет ограничения по трафику. Оформить её можно в Duality VPN по кнопке ниже.",
    },
    TelegramNotice.TRAFFIC_SUSPENDED_UNTIL: {
        "en": "You have used all the traffic in your plan. The VPN connection is paused until {until}.\n"
              "A subscription has no traffic limit. You can get one in Duality VPN with the button below.",
        "es": "Has usado todo el tráfico de tu plan. La conexión VPN está en pausa hasta el {until}.\n"
              "Una suscripción no tiene límite de tráfico. Puedes obtenerla en Duality VPN con el botón de abajo.",
        "pt": "Você usou todo o tráfego do seu plano. A conexão VPN está pausada até {until}.\n"
              "A assinatura não tem limite de tráfego. Você pode assinar no Duality VPN pelo botão abaixo.",
        "ru": "Трафик по вашему тарифу израсходован. VPN-подключение приостановлено и возобновится {until}.\n"
              "У подписки нет ограничения по трафику. Оформить её можно в Duality VPN по кнопке ниже.",
    },
    TelegramNotice.PURCHASE_UNAVAILABLE: {
        "en": "This purchase is not available at the moment. Open the list of plans again and retry.",
        "es": "Esta compra no está disponible en este momento. Abre de nuevo la lista de planes y vuelve a intentarlo.",
        "pt": "Esta compra não está disponível no momento. Abra a lista de planos de novo e tente outra vez.",
        "ru": "Сейчас эта покупка недоступна. Откройте список тарифов ещё раз и повторите попытку.",
    },
    TelegramNotice.PURCHASE_ALREADY_SUBSCRIBED: {
        "en": "You already have an active subscription. It is managed where you bought it. No payment was taken.",
        "es": "Ya tienes una suscripción activa. Se gestiona donde la compraste. No se ha cobrado nada.",
        "pt": "Você já tem uma assinatura ativa. Ela é gerenciada onde você a comprou. Nada foi cobrado.",
        "ru": "У вас уже есть активная подписка. Она управляется там, где была оформлена. Оплата не списана.",
    },
    TelegramNotice.PURCHASE_STARS_SUBSCRIBED: {
        "en": "You already have a subscription in this bot. It renews automatically every 30 days. "
              "No payment was taken.",
        "es": "Ya tienes una suscripción en este bot. Se renueva automáticamente cada 30 días. No se ha cobrado nada.",
        "pt": "Você já tem uma assinatura neste bot. Ela é renovada automaticamente a cada 30 dias. Nada foi cobrado.",
        "ru": "У вас уже есть подписка в этом боте. Она продлевается автоматически каждые 30 дней. "
              "Оплата не списана.",
    },
    TelegramNotice.PURCHASE_STARS_CANCELLED: {
        "en": "Your subscription is cancelled and ends on {until}. You can subscribe again during the last {days} "
              "days before that date. No payment was taken.",
        "es": "Tu suscripción está cancelada y termina el {until}. Puedes volver a suscribirte en los últimos "
              "{days} días antes de esa fecha. No se ha cobrado nada.",
        "pt": "Sua assinatura está cancelada e termina em {until}. Você pode assinar de novo nos últimos {days} "
              "dias antes dessa data. Nada foi cobrado.",
        "ru": "Ваша подписка отменена и закончится {until}. Оформить её снова можно в последние {days} дня "
              "перед этой датой. Оплата не списана.",
    },
    TelegramNotice.PURCHASE_LIFETIME: {
        "en": "Your account has lifetime access. There is nothing to buy. No payment was taken.",
        "es": "Tu cuenta tiene acceso de por vida. No hay nada que comprar. No se ha cobrado nada.",
        "pt": "Sua conta tem acesso vitalício. Não há nada a comprar. Nada foi cobrado.",
        "ru": "У вашего аккаунта бессрочный доступ. Покупать ничего не нужно. Оплата не списана.",
    },
    TelegramNotice.PURCHASE_POLICIES: {
        "en": "Accept the Terms of Service and policies in the app first. No payment was taken.",
        "es": "Primero acepta los Términos del servicio y las políticas en la app. No se ha cobrado nada.",
        "pt": "Primeiro aceite os Termos de Serviço e as políticas no app. Nada foi cobrado.",
        "ru": "Сначала примите условия использования и политики в приложении. Оплата не списана.",
    },
    TelegramNotice.INVOICE_TITLE: {
        "en": "Duality VPN {plan}, monthly",
        "es": "Duality VPN {plan}, mensual",
        "pt": "Duality VPN {plan}, mensal",
        "ru": "Duality VPN {plan}, на месяц",
    },
    TelegramNotice.INVOICE_DESCRIPTION: {
        "en": "Duality VPN {plan}: unlimited traffic and premium servers. Renews every {days} days. "
              "You can cancel it in Telegram at any time.",
        "es": "Duality VPN {plan}: tráfico ilimitado y servidores premium. Se renueva cada {days} días. "
              "Puedes cancelarla en Telegram en cualquier momento.",
        "pt": "Duality VPN {plan}: tráfego ilimitado e servidores premium. Renova a cada {days} dias. "
              "Você pode cancelar no Telegram a qualquer momento.",
        "ru": "Duality VPN {plan}: безлимитный трафик и премиум-серверы. Продлевается каждые {days} дней. "
              "Отменить подписку можно в Telegram в любой момент.",
    },
    TelegramNotice.INVOICE_DESCRIPTION_DISCOUNTED: {
        "en": "Duality VPN {plan}: unlimited traffic and premium servers. {days} days at {percent}% off with the "
              "code you entered. Paid once, it does not renew.",
        "es": "Duality VPN {plan}: tráfico ilimitado y servidores premium. {days} días con un {percent} % de "
              "descuento por el código que introdujiste. Pago único, no se renueva.",
        "pt": "Duality VPN {plan}: tráfego ilimitado e servidores premium. {days} dias com {percent}% de desconto "
              "pelo código que você inseriu. Pagamento único, não renova.",
        "ru": "Duality VPN {plan}: безлимитный трафик и премиум-серверы. {days} дней со скидкой {percent}% по "
              "введённому коду. Оплата один раз, без продления.",
    },
    TelegramNotice.BOT_WELCOME: {
        "en": "<b>Duality VPN</b>\nOpen the app to get your access link for Happ or incy.\n"
              "You can also check your traffic and choose a plan there.",
        "es": "<b>Duality VPN</b>\nAbre la app para obtener tu enlace de acceso para Happ o incy.\n"
              "Ahí también puedes ver tu tráfico y elegir un plan.",
        "pt": "<b>Duality VPN</b>\nAbra o app para obter seu link de acesso para Happ ou incy.\n"
              "Lá você também pode ver seu tráfego e escolher um plano.",
        "ru": "<b>Duality VPN</b>\nОткройте приложение, чтобы получить ссылку доступа для Happ или incy.\n"
              "Там же можно посмотреть трафик и выбрать тариф.",
    },
    TelegramNotice.BOT_OPEN_APP: {
        "en": "Your access link, traffic and plans are in the app.",
        "es": "Tu enlace de acceso, el tráfico y los planes están en la app.",
        "pt": "Seu link de acesso, o tráfego e os planos estão no app.",
        "ru": "Ссылка доступа, трафик и тарифы находятся в приложении.",
    },
    TelegramNotice.BOT_OPEN_BUTTON: {
        "en": "Open Duality VPN",
        "es": "Abrir Duality VPN",
        "pt": "Abrir Duality VPN",
        "ru": "Открыть Duality VPN",
    },
    TelegramNotice.BOT_WEBSITE_BUTTON: {
        "en": "Our website",
        "es": "Nuestro sitio web",
        "pt": "Nosso site",
        "ru": "Наш сайт",
    },
    TelegramNotice.BOT_TOS_BUTTON: {
        "en": "Terms of Service",
        "es": "Términos del servicio",
        "pt": "Termos de Serviço",
        "ru": "Условия использования",
    },
    TelegramNotice.BOT_PRIVACY_BUTTON: {
        "en": "Privacy Policy",
        "es": "Política de privacidad",
        "pt": "Política de Privacidade",
        "ru": "Политика конфиденциальности",
    },
    TelegramNotice.BOT_TERMS: {
        "en": "<b>Terms and policies</b>\n<a href=\"{tos}\">Terms of Service</a>\n"
              "<a href=\"{privacy}\">Privacy Policy</a>\n<a href=\"{bandwidth}\">Bandwidth Policy</a>\n"
              "Telegram support cannot help with purchases made in this bot: email us at {email}.",
        "es": "<b>Términos y políticas</b>\n<a href=\"{tos}\">Términos del servicio</a>\n"
              "<a href=\"{privacy}\">Política de privacidad</a>\n<a href=\"{bandwidth}\">Política de uso del tráfico</a>\n"
              "El soporte de Telegram no puede ayudar con las compras hechas en este bot: escríbenos a {email}.",
        "pt": "<b>Termos e políticas</b>\n<a href=\"{tos}\">Termos de Serviço</a>\n"
              "<a href=\"{privacy}\">Política de Privacidade</a>\n<a href=\"{bandwidth}\">Política de Uso de Tráfego</a>\n"
              "O suporte do Telegram não pode ajudar com compras feitas neste bot: escreva para {email}.",
        "ru": "<b>Условия и правила</b>\n<a href=\"{tos}\">Условия использования</a>\n"
              "<a href=\"{privacy}\">Политика конфиденциальности</a>\n"
              "<a href=\"{bandwidth}\">Правила использования трафика</a>\n"
              "Поддержка Telegram не может помочь с покупками в этом боте: напишите нам на {email}.",
    },
    TelegramNotice.BOT_SUPPORT: {
        "en": "<b>Support</b>\nEmail us at {email}.\nYour subscription and VPN setup are in the app.\n"
              "Telegram support cannot help with purchases made in this bot.",
        "es": "<b>Soporte</b>\nEscríbenos a {email}.\nTu suscripción y la configuración de la VPN están en la app.\n"
              "El soporte de Telegram no puede ayudar con las compras hechas en este bot.",
        "pt": "<b>Suporte</b>\nEscreva para {email}.\nSua assinatura e a configuração da VPN estão no app.\n"
              "O suporte do Telegram não pode ajudar com compras feitas neste bot.",
        "ru": "<b>Поддержка</b>\nНапишите нам на {email}.\nПодписка и настройка VPN находятся в приложении.\n"
              "Поддержка Telegram не может помочь с покупками в этом боте.",
    },
    TelegramNotice.BOT_PAYSUPPORT: {
        "en": "<b>Payment help</b>\nFor a problem with a Telegram Stars payment or a refund request, "
              "email {email}.\nInclude your Telegram username and the payment date.\nRefunds are returned in Stars.\n"
              "Telegram support cannot help with purchases made in this bot.",
        "es": "<b>Ayuda con pagos</b>\nSi tienes un problema con un pago en Telegram Stars o quieres un reembolso, "
              "escribe a {email}.\nIndica tu usuario de Telegram y la fecha del pago.\n"
              "Los reembolsos se devuelven en Stars.\n"
              "El soporte de Telegram no puede ayudar con las compras hechas en este bot.",
        "pt": "<b>Ajuda com pagamentos</b>\nSe tiver um problema com um pagamento em Telegram Stars ou quiser um "
              "reembolso, escreva para {email}.\nInforme seu usuário do Telegram e a data do pagamento.\n"
              "Os reembolsos são devolvidos em Stars.\n"
              "O suporte do Telegram não pode ajudar com compras feitas neste bot.",
        "ru": "<b>Помощь с оплатой</b>\nЕсли возникла проблема с оплатой в Telegram Stars или нужен возврат, "
              "напишите на {email}.\nУкажите ваш username в Telegram и дату оплаты.\n"
              "Средства возвращаются в Stars.\n"
              "Поддержка Telegram не может помочь с покупками в этом боте.",
    },
    TelegramNotice.COMMAND_START: {
        "en": "Open Duality VPN", "es": "Abrir Duality VPN", "pt": "Abrir Duality VPN", "ru": "Открыть Duality VPN",
    },
    TelegramNotice.COMMAND_TERMS: {
        "en": "Terms and policies", "es": "Términos y políticas", "pt": "Termos e políticas",
        "ru": "Условия и правила",
    },
    TelegramNotice.COMMAND_SUPPORT: {
        "en": "Contact support", "es": "Contactar con soporte", "pt": "Falar com o suporte",
        "ru": "Связаться с поддержкой",
    },
    TelegramNotice.COMMAND_PAYSUPPORT: {
        "en": "Payment help", "es": "Ayuda con pagos", "pt": "Ajuda com pagamentos", "ru": "Помощь с оплатой",
    },
    TelegramNotice.BOT_DESCRIPTION: {
        "en": "Duality VPN protects your internet connection.\nThis bot gives you an access link for Happ or incy.\n"
              "You can pay for a plan with Telegram Stars.\nFor help, send /support.",
        "es": "Duality VPN protege tu conexión a internet.\nEste bot te da un enlace de acceso para Happ o incy.\n"
              "Puedes pagar un plan con Telegram Stars.\nSi necesitas ayuda, envía /support.",
        "pt": "Duality VPN protege sua conexão com a internet.\nEste bot fornece um link de acesso para Happ ou incy.\n"
              "Você pode pagar um plano com Telegram Stars.\nSe precisar de ajuda, envie /support.",
        "ru": "Duality VPN защищает ваше подключение к интернету.\nЭтот бот выдаёт ссылку доступа для Happ или incy.\n"
              "Тариф можно оплатить в Telegram Stars.\nЕсли нужна помощь, отправьте /support.",
    },
    TelegramNotice.BOT_SHORT_DESCRIPTION: {
        "en": "VPN access for Happ and incy. Plans in Telegram Stars.",
        "es": "Acceso VPN para Happ e incy. Planes con Telegram Stars.",
        "pt": "Acesso VPN para Happ e incy. Planos com Telegram Stars.",
        "ru": "Доступ к VPN для Happ и incy. Тарифы в Telegram Stars.",
    },
    TelegramNotice.BOT_PAYMENT_GRANTED: {
        "en": "Payment received. Your subscription is active until {until}.\n"
              "Refresh the subscription in your VPN app to get all servers.",
        "es": "Pago recibido. Tu suscripción está activa hasta el {until}.\n"
              "Actualiza la suscripción en tu app de VPN para tener todos los servidores.",
        "pt": "Pagamento recebido. Sua assinatura está ativa até {until}.\n"
              "Atualize a assinatura no seu app de VPN para ter todos os servidores.",
        "ru": "Оплата получена. Подписка активна до {until}.\n"
              "Обновите подписку в VPN-приложении, чтобы получить все серверы.",
    },
    TelegramNotice.BOT_PAYMENT_REGISTERED: {
        "en": "Payment received. Your subscription is being activated.\n"
              "In a minute, refresh the subscription in your VPN app to get all servers.",
        "es": "Pago recibido. Tu suscripción se está activando.\n"
              "En un minuto, actualiza la suscripción en tu app de VPN para tener todos los servidores.",
        "pt": "Pagamento recebido. Sua assinatura está sendo ativada.\n"
              "Em um minuto, atualize a assinatura no seu app de VPN para ter todos os servidores.",
        "ru": "Оплата получена. Подписка активируется.\n"
              "Через минуту обновите подписку в VPN-приложении, чтобы получить все серверы.",
    },
    TelegramNotice.BOT_PAYMENT_PENDING: {
        "en": "Payment received. Your subscription will be activated within a few minutes. "
              "You will get a message in this chat when it is ready.",
        "es": "Pago recibido. Tu suscripción se activará en unos minutos. "
              "Recibirás un mensaje en este chat cuando esté lista.",
        "pt": "Pagamento recebido. Sua assinatura será ativada em alguns minutos. "
              "Você receberá uma mensagem neste chat quando estiver pronta.",
        "ru": "Оплата получена. Подписка будет активирована в течение нескольких минут. "
              "Когда она будет готова, в этом чате появится сообщение.",
    },
    TelegramNotice.BOT_PAYMENT_CHECKING: {
        "en": "Payment received. Support is reviewing it and will activate your subscription. Do not pay again.",
        "es": "Pago recibido. El equipo de soporte lo está revisando y activará tu suscripción. No vuelvas a pagar.",
        "pt": "Pagamento recebido. O suporte está analisando o pagamento e vai ativar sua assinatura. "
              "Não pague de novo.",
        "ru": "Оплата получена. Поддержка проверяет её и активирует подписку. Не оплачивайте повторно.",
    },
    TelegramNotice.BOT_PAYMENT_REFUNDED: {
        "en": "Your payment could not be applied, so the Stars have been returned to you in full.",
        "es": "Tu pago no se pudo aplicar, así que te hemos devuelto las Stars por completo.",
        "pt": "Não foi possível aplicar o seu pagamento, então as Stars foram devolvidas integralmente.",
        "ru": "Оплату не удалось применить, поэтому Stars полностью возвращены вам.",
    },
    TelegramNotice.EMAIL_CHANGE_APPROVE: {
        "en": "Someone asked to set <b>{email}</b> as the email of your Duality VPN account.\n"
              "If it was you, approve it with the button below within 24 hours. "
              "If not, ignore this message: your account stays as it is.",
        "es": "Alguien ha pedido poner <b>{email}</b> como correo de tu cuenta de Duality VPN.\n"
              "Si fuiste tú, apruébalo con el botón de abajo en las próximas 24 horas. "
              "Si no, ignora este mensaje: tu cuenta no cambia.",
        "pt": "Alguém pediu para usar <b>{email}</b> como e-mail da sua conta Duality VPN.\n"
              "Se foi você, aprove com o botão abaixo em até 24 horas. "
              "Se não, ignore esta mensagem: sua conta continua como está.",
        "ru": "Кто-то запросил привязку email <b>{email}</b> к вашему аккаунту Duality VPN.\n"
              "Если это были вы, подтвердите её кнопкой ниже в течение 24 часов. "
              "Если нет, проигнорируйте это сообщение: аккаунт не изменится.",
    },
    TelegramNotice.EMAIL_CHANGE_BUTTON: {
        "en": "Approve the email",
        "es": "Aprobar el correo",
        "pt": "Aprovar o e-mail",
        "ru": "Подтвердить email",
    },
    TelegramNotice.BOT_PAYMENT_NOT_APPLIED: {
        "en": "Payment received, but the subscription could not be activated automatically. "
              "Support has been notified and will resolve it. Do not pay again.",
        "es": "Pago recibido, pero la suscripción no se pudo activar automáticamente. "
              "El equipo de soporte ya está avisado y lo resolverá. No vuelvas a pagar.",
        "pt": "Pagamento recebido, mas não foi possível ativar a assinatura automaticamente. "
              "O suporte já foi avisado e vai resolver. Não pague de novo.",
        "ru": "Оплата получена, но подписку не удалось активировать автоматически. "
              "Поддержка уже уведомлена и решит вопрос. Не оплачивайте повторно.",
    },
    TelegramNotice.PARTNER_BOUND: {
        "en": "Welcome to the Duality partner program. Your campaign: {campaign}.\n"
              "Send /partner to see your customers, earnings and payouts.",
        "es": "Te damos la bienvenida al programa de socios de Duality. Tu campaña: {campaign}.\n"
              "Envía /partner para ver tus clientes, ganancias y pagos.",
        "pt": "Boas-vindas ao programa de parceiros da Duality. Sua campanha: {campaign}.\n"
              "Envie /partner para ver seus clientes, ganhos e pagamentos.",
        "ru": "Добро пожаловать в партнёрскую программу Duality. Ваша кампания: {campaign}.\n"
              "Отправьте /partner, чтобы увидеть клиентов, заработок и выплаты.",
    },
    TelegramNotice.PARTNER_INVITE_INVALID: {
        "en": "This partner link has expired or has already been used. Ask us for a new one.",
        "es": "Este enlace de socio ha caducado o ya se ha usado. Pídenos uno nuevo.",
        "pt": "Este link de parceiro expirou ou já foi usado. Peça um novo para nós.",
        "ru": "Срок действия этой партнёрской ссылки истёк, или она уже использована. Попросите у нас новую.",
    },
    TelegramNotice.PARTNER_OTHER_CAMPAIGN: {
        "en": "This Telegram account is already linked to another partner campaign. Write to us if that needs "
              "to change.",
        "es": "Esta cuenta de Telegram ya está vinculada a otra campaña de socio. Escríbenos si hay que "
              "cambiarlo.",
        "pt": "Esta conta do Telegram já está vinculada a outra campanha de parceiro. Escreva para nós se isso "
              "precisar mudar.",
        "ru": "Этот аккаунт Telegram уже привязан к другой партнёрской кампании. Напишите нам, если это нужно "
              "изменить.",
    },
    TelegramNotice.PARTNER_NOT_BOUND: {
        "en": "This command is for Duality partners. To become one, send /start partner.",
        "es": "Este comando es para socios de Duality. Para hacerte socio, envía /start partner.",
        "pt": "Este comando é para parceiros da Duality. Para se tornar parceiro, envie /start partner.",
        "ru": "Эта команда для партнёров Duality. Чтобы стать партнёром, отправьте /start partner.",
    },
    TelegramNotice.PARTNER_OVERVIEW: {
        "en": "<b>Partner: {campaign}</b>\n"
              "Entered your code: {entered}\n"
              "Paying customers: {paying}\n"
              "Payments: {sales}, refunds: {refunds}\n"
              "Earned: {earned}\n"
              "Payable (after the waiting period): {payable}\n"
              "Paid out: {paid}\n"
              "Requested: {requested}\n"
              "Available now: {available}\n"
              "Payout wallet (USDC on Polygon PoS): {wallet}",
        "es": "<b>Socio: {campaign}</b>\n"
              "Introdujeron tu código: {entered}\n"
              "Clientes que pagan: {paying}\n"
              "Pagos: {sales}, reembolsos: {refunds}\n"
              "Ganado: {earned}\n"
              "Cobrable (tras el periodo de espera): {payable}\n"
              "Pagado: {paid}\n"
              "Solicitado: {requested}\n"
              "Disponible ahora: {available}\n"
              "Billetera de pago (USDC en Polygon PoS): {wallet}",
        "pt": "<b>Parceiro: {campaign}</b>\n"
              "Inseriram seu código: {entered}\n"
              "Clientes pagantes: {paying}\n"
              "Pagamentos: {sales}, reembolsos: {refunds}\n"
              "Ganho: {earned}\n"
              "A receber (após o período de espera): {payable}\n"
              "Pago: {paid}\n"
              "Solicitado: {requested}\n"
              "Disponível agora: {available}\n"
              "Carteira de pagamento (USDC na Polygon PoS): {wallet}",
        "ru": "<b>Партнёр: {campaign}</b>\n"
              "Ввели ваш код: {entered}\n"
              "Платящих клиентов: {paying}\n"
              "Платежей: {sales}, возвратов: {refunds}\n"
              "Заработано: {earned}\n"
              "К выплате (после периода ожидания): {payable}\n"
              "Выплачено: {paid}\n"
              "Запрошено: {requested}\n"
              "Доступно сейчас: {available}\n"
              "Кошелёк для выплат (USDC в сети Polygon PoS): {wallet}",
    },
    TelegramNotice.PARTNER_NO_WALLET: {
        "en": "not set",
        "es": "sin indicar",
        "pt": "não definida",
        "ru": "не указан",
    },
    TelegramNotice.PARTNER_SET_WALLET: {
        "en": "To get paid, set your wallet for USDC on Polygon (PoS): send /partner_wallet followed by the "
              "address (0x...).",
        "es": "Para cobrar, indica tu billetera de USDC en Polygon (PoS): envía /partner_wallet seguido de la "
              "dirección (0x...).",
        "pt": "Para receber, defina sua carteira de USDC na Polygon (PoS): envie /partner_wallet seguido do "
              "endereço (0x...).",
        "ru": "Чтобы получать выплаты, укажите кошелёк для USDC в сети Polygon (PoS): отправьте /partner_wallet "
              "и адрес (0x...) через пробел.",
    },
    TelegramNotice.PARTNER_WALLET_OUTDATED: {
        "en": "We now pay in USDC on Polygon (PoS), and your saved address is a USDT TRC-20 one, so we cannot pay "
              "to it. Send /partner_wallet followed by your USDC address on Polygon (PoS), which starts with 0x.",
        "es": "Ahora pagamos en USDC en Polygon (PoS), y la dirección que guardaste es de USDT TRC-20, así que no "
              "podemos pagar a ella. Envía /partner_wallet seguido de tu dirección de USDC en Polygon (PoS), que "
              "empieza por 0x.",
        "pt": "Agora pagamos em USDC na Polygon (PoS), e o endereço salvo é de USDT TRC-20, então não podemos "
              "pagar para ele. Envie /partner_wallet seguido do seu endereço de USDC na Polygon (PoS), que começa "
              "com 0x.",
        "ru": "Теперь мы платим в USDC в сети Polygon (PoS). Сохранённый у вас адрес относится к USDT TRC-20, "
              "и на него мы платить не можем. Отправьте /partner_wallet и через пробел ваш адрес USDC в сети Polygon (PoS), "
              "он начинается с 0x.",
    },
    TelegramNotice.PARTNER_CAN_REQUEST: {
        "en": "To get paid, send /partner_payout. We pay within {days} days of the request.",
        "es": "Para cobrar, envía /partner_payout. Pagamos en un plazo de {days} días desde la solicitud.",
        "pt": "Para receber, envie /partner_payout. Pagamos em até {days} dias após a solicitação.",
        "ru": "Чтобы получить выплату, отправьте /partner_payout. Мы платим в течение {days} дн. с момента запроса.",
    },
    TelegramNotice.PARTNER_BELOW_MINIMUM: {
        "en": "Payouts start at {minimum}. Earnings become payable {delay} days after the end of the month of "
              "the payment.",
        "es": "Los pagos empiezan desde {minimum}. Las ganancias se pueden cobrar {delay} días después del "
              "final del mes del pago.",
        "pt": "Os pagamentos começam a partir de {minimum}. Os ganhos ficam disponíveis {delay} dias após o fim "
              "do mês do pagamento.",
        "ru": "Выплата возможна от {minimum}. Заработок становится доступен через {delay} дн. после окончания "
              "месяца платежа.",
    },
    TelegramNotice.PARTNER_REQUEST_OPEN: {
        "en": "Your payout request for {amount} is open. We pay it by {date}.",
        "es": "Tu solicitud de pago de {amount} está abierta. La pagamos antes del {date}.",
        "pt": "Sua solicitação de pagamento de {amount} está aberta. Pagamos até {date}.",
        "ru": "Ваш запрос на выплату {amount} принят. Мы заплатим до {date}.",
    },
    TelegramNotice.PARTNER_WALLET_INVALID: {
        "en": "That is not an address for USDC on Polygon (PoS). It starts with 0x and has 42 characters. Copy it "
              "from your wallet and send /partner_wallet followed by the address.",
        "es": "Esa no es una dirección de USDC en Polygon (PoS). Empieza por 0x y tiene 42 caracteres. Cópiala de "
              "tu billetera y envía /partner_wallet seguido de la dirección.",
        "pt": "Isso não é um endereço de USDC na Polygon (PoS). Ele começa com 0x e tem 42 caracteres. Copie-o da "
              "sua carteira e envie /partner_wallet seguido do endereço.",
        "ru": "Это не адрес USDC в сети Polygon (PoS). Он начинается с 0x и состоит из 42 символов. Скопируйте его "
              "из кошелька и отправьте /partner_wallet и адрес через пробел.",
    },
    TelegramNotice.PARTNER_WALLET_SET: {
        "en": "Payout wallet saved: {wallet}. New payout requests go to it.",
        "es": "Billetera de pago guardada: {wallet}. Las nuevas solicitudes de pago irán a ella.",
        "pt": "Carteira de pagamento salva: {wallet}. As novas solicitações de pagamento vão para ela.",
        "ru": "Кошелёк для выплат сохранён: {wallet}. Новые выплаты пойдут на него.",
    },
    TelegramNotice.PARTNER_PAYOUT_REQUESTED: {
        "en": "Payout request received: {amount} to {wallet}. We pay within {days} days, by {date}.",
        "es": "Solicitud de pago recibida: {amount} a {wallet}. Pagamos en un plazo de {days} días, antes del "
              "{date}.",
        "pt": "Solicitação de pagamento recebida: {amount} para {wallet}. Pagamos em até {days} dias, até "
              "{date}.",
        "ru": "Запрос на выплату принят: {amount} на {wallet}. Мы платим в течение {days} дн., до {date}.",
    },
    TelegramNotice.PARTNER_PAYOUT_PAID: {
        "en": "We have sent {amount} to {wallet}. Transaction: {tx}",
        "es": "Hemos enviado {amount} a {wallet}. Transacción: {tx}",
        "pt": "Enviamos {amount} para {wallet}. Transação: {tx}",
        "ru": "Мы отправили {amount} на {wallet}. Транзакция: {tx}",
    },
    TelegramNotice.PARTNER_PAYOUT_REJECTED: {
        "en": "Your payout request for {amount} was declined: {reason}\n"
              "The amount is back in your balance.",
        "es": "Tu solicitud de pago de {amount} ha sido rechazada: {reason}\n"
              "El importe vuelve a tu saldo.",
        "pt": "Sua solicitação de pagamento de {amount} foi recusada: {reason}\n"
              "O valor voltou para o seu saldo.",
        "ru": "Запрос на выплату {amount} отклонён: {reason}\n"
              "Сумма снова доступна на вашем балансе.",
    },
    TelegramNotice.PARTNER_UNAVAILABLE: {
        "en": "Something went wrong. Try again in a few minutes.",
        "es": "Algo salió mal. Inténtalo de nuevo en unos minutos.",
        "pt": "Algo deu errado. Tente de novo em alguns minutos.",
        "ru": "Что-то пошло не так. Попробуйте через несколько минут.",
    },
    TelegramNotice.PARTNER_SIGNED_UP: {
        "en": "You are now a Duality partner. Your campaign: {campaign}.",
        "es": "Ya eres socio de Duality. Tu campaña: {campaign}.",
        "pt": "Agora você é parceiro da Duality. Sua campanha: {campaign}.",
        "ru": "Теперь вы партнёр Duality. Ваша кампания: {campaign}.",
    },
    TelegramNotice.PARTNER_ALREADY: {
        "en": "You are already a Duality partner. Your campaign: {campaign}.",
        "es": "Ya eres socio de Duality. Tu campaña: {campaign}.",
        "pt": "Você já é parceiro da Duality. Sua campanha: {campaign}.",
        "ru": "Вы уже партнёр Duality. Ваша кампания: {campaign}.",
    },
    TelegramNotice.PARTNER_SHARE: {
        "en": "Your code: <b>{code}</b>\n"
              "Your link: {link}\n"
              "Share the link. Whoever opens it sees your code and the buttons to install the app. A follower who "
              "enters the code in the app under \"Enter a code\" and then buys a subscription is your customer.",
        "es": "Tu código: <b>{code}</b>\n"
              "Tu enlace: {link}\n"
              "Comparte el enlace. Quien lo abre ve tu código y los botones para instalar la app. Quien introduce "
              "el código en la app, en \"Introducir un código\", y luego compra una suscripción es tu cliente.",
        "pt": "Seu código: <b>{code}</b>\n"
              "Seu link: {link}\n"
              "Compartilhe o link. Quem abre vê seu código e os botões para instalar o app. Quem insere o código "
              "no app, em \"Introduzir um código\", e depois compra uma assinatura é seu cliente.",
        "ru": "Ваш код: <b>{code}</b>\n"
              "Ваша ссылка: {link}\n"
              "Делитесь ссылкой. По ней видно ваш код и кнопки установки приложения. Кто введёт код в приложении "
              "в разделе «Ввести код» и затем купит подписку, становится вашим клиентом.",
    },
    TelegramNotice.PARTNER_COMMANDS: {
        "en": "/partner: your customers, earnings and payouts\n"
              "/partner_wallet &lt;address&gt;: your wallet for payouts in USDC on Polygon (PoS)\n"
              "/partner_payout: request a payout",
        "es": "/partner: tus clientes, ganancias y pagos\n"
              "/partner_wallet &lt;dirección&gt;: tu billetera para los pagos en USDC en Polygon (PoS)\n"
              "/partner_payout: solicitar un pago",
        "pt": "/partner: seus clientes, ganhos e pagamentos\n"
              "/partner_wallet &lt;endereço&gt;: sua carteira para os pagamentos em USDC na Polygon (PoS)\n"
              "/partner_payout: solicitar um pagamento",
        "ru": "/partner: ваши клиенты, заработок и выплаты\n"
              "/partner_wallet &lt;адрес&gt;: кошелёк для выплат в USDC в сети Polygon (PoS)\n"
              "/partner_payout: запросить выплату",
    },
    TelegramNotice.PARTNER_TERMS_FIRST: {
        "en": "Before you get a code, accept the Partner Terms.",
        "es": "Antes de recibir un código, acepta los Términos para socios.",
        "pt": "Antes de receber um código, aceite os Termos para parceiros.",
        "ru": "Чтобы получить код, сначала примите Условия партнёрской программы.",
    },
    TelegramNotice.PARTNER_TERMS: {
        "en": "<a href=\"{link}\">Partner Terms v{version}</a>: how customers are counted, your share and payouts. "
              "Read them, then tap the button below to accept them.",
        "es": "<a href=\"{link}\">Términos para socios v{version}</a>: cómo se cuentan los clientes, tu parte y "
              "los pagos. Léelos y pulsa el botón de abajo para aceptarlos.",
        "pt": "<a href=\"{link}\">Termos para parceiros v{version}</a>: como os clientes são contados, sua parte e "
              "os pagamentos. Leia e toque no botão abaixo para aceitá-los.",
        "ru": "<a href=\"{link}\">Условия партнёрской программы v{version}</a>: как считаются клиенты, ваша доля "
              "и выплаты. Прочитайте их и нажмите кнопку ниже, чтобы принять.",
    },
    TelegramNotice.PARTNER_TERMS_BUTTON: {
        "en": "I accept the Partner Terms v{version}",
        "es": "Acepto los Términos para socios v{version}",
        "pt": "Aceito os Termos para parceiros v{version}",
        "ru": "Принимаю Условия партнёрской программы v{version}",
    },
    TelegramNotice.PARTNER_TERMS_ACCEPTED: {
        "en": "You accepted the Partner Terms v{version}.",
        "es": "Aceptaste los Términos para socios v{version}.",
        "pt": "Você aceitou os Termos para parceiros v{version}.",
        "ru": "Вы приняли Условия партнёрской программы v{version}.",
    },
    TelegramNotice.BOT_CODE_APPLIED: {
        "en": "Code <b>{code}</b> is applied to your account. The bonus is already there.",
        "es": "El código <b>{code}</b> se aplicó a tu cuenta. El bono ya está ahí.",
        "pt": "O código <b>{code}</b> foi aplicado à sua conta. O bônus já está lá.",
        "ru": "Код <b>{code}</b> применён к вашему аккаунту. Бонус уже начислен.",
    },
    TelegramNotice.PLANS_CHOOSE: {
        "en": "<b>Plans</b>\nChoose a plan and a period to see the price.",
        "es": "<b>Planes</b>\nElige un plan y un periodo para ver el precio.",
        "pt": "<b>Planos</b>\nEscolha um plano e um período para ver o preço.",
        "ru": "<b>Тарифы</b>\nВыберите тариф и срок, чтобы увидеть цену.",
    },
    TelegramNotice.PLANS_EMPTY: {
        "en": "Plans are not available here right now. You can choose one in the app.",
        "es": "Ahora mismo no hay planes disponibles aquí. Puedes elegir uno en la app.",
        "pt": "No momento não há planos disponíveis aqui. Você pode escolher um no app.",
        "ru": "Сейчас здесь нет доступных тарифов. Выбрать тариф можно в приложении.",
    },
    TelegramNotice.PLANS_PRODUCT: {
        "en": "<b>Duality VPN {plan}, {period}</b>\nChoose how to pay.",
        "es": "<b>Duality VPN {plan}, {period}</b>\nElige cómo pagar.",
        "pt": "<b>Duality VPN {plan}, {period}</b>\nEscolha como pagar.",
        "ru": "<b>Duality VPN {plan}, {period}</b>\nВыберите способ оплаты.",
    },
    # 💳 marks a payment method outside Stars, whichever it is.
    TelegramNotice.PLANS_PAY_BUTTON: {
        "en": "💳 Pay {price} · {method}",
        "es": "💳 Pagar {price} · {method}",
        "pt": "💳 Pagar {price} · {method}",
        "ru": "💳 Оплатить {price} · {method}",
    },
    TelegramNotice.PLANS_METHOD_UNAVAILABLE: {
        "en": "Payment with {method} is temporarily unavailable. No payment was taken.\n"
              "Write to support and we will help you subscribe.",
        "es": "El pago con {method} no está disponible temporalmente. No se ha cobrado nada.\n"
              "Escribe a soporte y te ayudaremos a suscribirte.",
        "pt": "O pagamento com {method} está temporariamente indisponível. Nada foi cobrado.\n"
              "Escreva para o suporte e ajudaremos você a assinar.",
        "ru": "Оплата способом «{method}» временно недоступна. Деньги не списаны.\n"
              "Напишите в поддержку, и мы поможем оформить подписку.",
    },
    TelegramNotice.PLANS_PAY_LINK: {
        "en": "Duality VPN {plan}, {period}: {price}. Pay with {method} at the link below.",
        "es": "Duality VPN {plan}, {period}: {price}. Paga con {method} en el enlace de abajo.",
        "pt": "Duality VPN {plan}, {period}: {price}. Pague com {method} no link abaixo.",
        "ru": "Duality VPN {plan}, {period}: {price}. Оплатите способом «{method}» по ссылке ниже.",
    },
    TelegramNotice.PLANS_BACK_BUTTON: {
        "en": "Back", "es": "Atrás", "pt": "Voltar", "ru": "Назад",
    },
    TelegramNotice.PLANS_MONTH: {
        "en": "1 month", "es": "1 mes", "pt": "1 mês", "ru": "1 месяц",
    },
    TelegramNotice.PLANS_YEAR: {
        "en": "1 year", "es": "1 año", "pt": "1 ano", "ru": "1 год",
    },
    TelegramNotice.COMMAND_PLANS: {
        "en": "Plans and prices", "es": "Planes y precios", "pt": "Planos e preços", "ru": "Тарифы и цены",
    },
}

# Chat messages, sent with parse_mode HTML. Every other text carries no markup.
HTML_NOTICES = frozenset({
    TelegramNotice.TRAFFIC_SUSPENDED, TelegramNotice.TRAFFIC_SUSPENDED_UNTIL,
    TelegramNotice.BOT_WELCOME, TelegramNotice.BOT_OPEN_APP,
    TelegramNotice.BOT_TERMS, TelegramNotice.BOT_SUPPORT, TelegramNotice.BOT_PAYSUPPORT,
    TelegramNotice.BOT_PAYMENT_GRANTED, TelegramNotice.BOT_PAYMENT_REGISTERED, TelegramNotice.BOT_PAYMENT_PENDING,
    TelegramNotice.BOT_PAYMENT_CHECKING, TelegramNotice.BOT_PAYMENT_NOT_APPLIED,
    TelegramNotice.BOT_PAYMENT_REFUNDED, TelegramNotice.EMAIL_CHANGE_APPROVE,
    TelegramNotice.PARTNER_BOUND,
    TelegramNotice.PARTNER_INVITE_INVALID,
    TelegramNotice.PARTNER_OTHER_CAMPAIGN,
    TelegramNotice.PARTNER_NOT_BOUND,
    TelegramNotice.PARTNER_OVERVIEW,
    TelegramNotice.PARTNER_SET_WALLET,
    TelegramNotice.PARTNER_WALLET_OUTDATED,
    TelegramNotice.PARTNER_CAN_REQUEST,
    TelegramNotice.PARTNER_BELOW_MINIMUM,
    TelegramNotice.PARTNER_REQUEST_OPEN,
    TelegramNotice.PARTNER_WALLET_INVALID,
    TelegramNotice.PARTNER_WALLET_SET,
    TelegramNotice.PARTNER_PAYOUT_REQUESTED,
    TelegramNotice.PARTNER_PAYOUT_PAID,
    TelegramNotice.PARTNER_PAYOUT_REJECTED,
    TelegramNotice.PARTNER_UNAVAILABLE,
    TelegramNotice.PARTNER_SIGNED_UP,
    TelegramNotice.PARTNER_ALREADY,
    TelegramNotice.PARTNER_SHARE,
    TelegramNotice.PARTNER_COMMANDS,
    TelegramNotice.PARTNER_TERMS_FIRST,
    TelegramNotice.PARTNER_TERMS,
    TelegramNotice.PARTNER_TERMS_ACCEPTED,
    TelegramNotice.BOT_CODE_APPLIED,
    TelegramNotice.PLANS_CHOOSE,
    TelegramNotice.PLANS_EMPTY,
    TelegramNotice.PLANS_PRODUCT,
    TelegramNotice.PLANS_METHOD_UNAVAILABLE,
    TelegramNotice.PLANS_PAY_LINK,
})


# Month names as a date "17 October" reads in each language (genitive in Russian).
_MONTHS: dict[str, tuple[str, ...]] = {
    "en": ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December"),
    "es": ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
           "noviembre", "diciembre"),
    "pt": ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
           "novembro", "dezembro"),
    "ru": ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября",
           "ноября", "декабря"),
}
_DAY_MONTH: dict[str, str] = {"en": "{day} {month}", "es": "{day} de {month}", "pt": "{day} de {month}",
                              "ru": "{day} {month}"}


def local_date(moment: datetime, language_code: str | None) -> str:
    """The day of ``moment`` (in UTC) as the user's language writes it: "17 October", "17 октября", ..."""
    language = notice_language(language_code)
    day: datetime = as_utc(moment)
    return _DAY_MONTH[language].format(day=day.day, month=_MONTHS[language][day.month - 1])


# The sign written after an amount in a currency that has one; any other currency is written by its code.
_CURRENCY_SIGNS: dict[str, str] = {"RUB": "₽", "EUR": "€", "USD": "$"}


def price_text(price: float, currency: str) -> str:
    """An amount as a buyer reads it: "100 ₽", "4.50 €"; whole amounts without decimals."""
    amount = f"{price:.0f}" if float(price).is_integer() else f"{price:.2f}"
    return f"{amount} {_CURRENCY_SIGNS.get(currency, currency)}"


def notice_language(language_code: str | None) -> str:
    """The language a notice is written in for a Telegram ``language_code``: one of ``LANGUAGES``."""
    code = (language_code or "").lower().replace("_", "-").split("-")[0]
    return code if code in LANGUAGES else DEFAULT_LANGUAGE


def notice_text(notice: TelegramNotice, language_code: str | None, **params: str) -> str:
    """
    Args:
        notice: Which message
        language_code: The account's Telegram language
        params: Values for the placeholders of the message

    Returns:
        The message in the user's language
    """
    if notice in HTML_NOTICES:
        # A value never adds markup.
        params = {name: html.escape(str(value), quote=True) for name, value in params.items()}
    return _TEXTS[notice][notice_language(language_code)].format(**params)
