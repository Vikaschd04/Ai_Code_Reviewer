package com.shop.core.event;

import de.hybris.platform.servicelayer.event.events.AbstractEvent;

public class OrderPlacedEvent extends AbstractEvent {
    private final String orderCode;

    public OrderPlacedEvent(final String orderCode) {
        this.orderCode = orderCode;
    }

    public String getOrderCode() {
        return orderCode;
    }
}
