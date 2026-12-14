"""Route simulated MCU return A to SPORT0, B to SPORT1. The ADC lanes stay put."""
def route_returns(data):
    assert len(data)%128==0
    for block in range(0,len(data),128):
        for i in range(block,block+64,8):
            data[i:i+4],data[i+64:i+68]=data[i+64:i+68],data[i:i+4]
