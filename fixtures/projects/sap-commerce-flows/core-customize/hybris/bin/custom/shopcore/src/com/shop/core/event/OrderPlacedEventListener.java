package com.shop.core.event;

import de.hybris.platform.servicelayer.event.impl.AbstractEventListener;

public class OrderPlacedEventListener extends AbstractEventListener<OrderPlacedEvent> {
    @Override
    protected void onEvent(final OrderPlacedEvent event) {
        // synthetic: sends a confirmation in a real project
    }
}
