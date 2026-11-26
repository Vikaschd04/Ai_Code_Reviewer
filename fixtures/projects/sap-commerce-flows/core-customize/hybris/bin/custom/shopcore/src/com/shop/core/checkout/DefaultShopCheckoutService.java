package com.shop.core.checkout;

import com.shop.core.event.OrderPlacedEvent;
import de.hybris.platform.processengine.BusinessProcessService;
import de.hybris.platform.servicelayer.config.ConfigurationService;
import de.hybris.platform.servicelayer.event.EventService;

public class DefaultShopCheckoutService {
    private BusinessProcessService businessProcessService;
    private EventService eventService;
    private ConfigurationService configurationService;

    public void placeOrder(final String orderCode) {
        final int rate = configurationService.getConfiguration().getInt("shop.loyalty.rate", 1);
        businessProcessService.startProcess(businessProcessService.createProcess(
                "order-process-" + orderCode, "order-process"));
        eventService.publishEvent(new OrderPlacedEvent(orderCode));
    }
}
