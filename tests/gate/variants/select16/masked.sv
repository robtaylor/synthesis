module select16 (
    input logic [15:0] hot,
    input logic [15:0][7:0] x,
    output logic [7:0] y
);
    logic [15:0] first;
    assign first = hot & (~hot + 16'd1);
    always_comb begin
        y = '0;
        for (int i = 0; i < 16; i++) y |= {8{first[i]}} & x[i];
    end
endmodule
