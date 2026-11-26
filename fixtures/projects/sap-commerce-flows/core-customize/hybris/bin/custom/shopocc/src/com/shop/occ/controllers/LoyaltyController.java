package com.shop.occ.controllers;

import com.shop.occ.dto.LoyaltyWsDTO;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestMethod;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping(value = "/{baseSiteId}/loyalty")
public class LoyaltyController {

    @RequestMapping(value = "/{customerId}",
            method = RequestMethod.GET)
    public LoyaltyWsDTO account(@PathVariable final String customerId) {
        return new LoyaltyWsDTO();
    }
}
