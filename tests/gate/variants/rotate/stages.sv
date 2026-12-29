module rotate (
    input logic [31:0] x,
    input logic [4:0] n,
    output logic [31:0] y
);
    always_comb begin
        y = x;
        for (int i = 0; i < 5; i++) if (n[i]) y = (y >> (1 << i)) | (y << (32 - (1 << i)));
    end
endmodule
